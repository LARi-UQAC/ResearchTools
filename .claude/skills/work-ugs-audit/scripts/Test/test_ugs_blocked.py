# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-06

"""
Offline tests of ugs_blocked.py (2026-12-06, owner request): a report that ends failed or with blocked steps names,
for each blocked ledger line, why and which file holds the result. Fictitious data only (R34), and no test line may
carry text of a report.
"""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ugs_blocked
from ugs_ledger import new_ledger, add_report, add_figures, set_mark

LEDGER_NOTE = "- [!] grade I01 - error=ValueError"


def ledger_with(*marks):
    """A ledger of one fictitious report R01 whose lines are the given (label, mark, note) tuples."""
    text = add_report(new_ledger("Test Ledger"), "R01", ["I01", "I02"])
    for label, mark, note in marks:
        text = set_mark(text, "R01", label, mark, note)
    return text


class TestBlockedLines(unittest.TestCase):

    def test_a_blocked_grade_line_names_its_code_its_reason_and_its_file(self):
        entries = ugs_blocked.blocked_lines(ledger_with(("grade I01", "!", "error=ValueError")), "R01", 1)
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual((entry["label"], entry["note"]), ("grade I01", "error=ValueError"))
        self.assertEqual(entry["file"], "loop-1/R01/grade.json")
        self.assertIn("unexpected error", entry["reason"])

    def test_the_unaudited_count_and_the_disagreement_count_have_their_own_reason(self):
        entries = ugs_blocked.blocked_lines(ledger_with(("audit", "!", "not_run=1 disagree=2")), "R01", 1)
        self.assertEqual(entries[0]["file"], "loop-1/R01/grade.json")
        self.assertIn("did not run", entries[0]["reason"])
        self.assertIn("professor decides", entries[0]["reason"])

    def test_an_older_flags_note_says_that_it_no_longer_blocks(self):
        entries = ugs_blocked.blocked_lines(ledger_with(("audit", "!", "flags=2")), "R01", 1)
        self.assertIn("no longer blocks", entries[0]["reason"])

    def test_a_note_the_table_does_not_know_is_printed_as_its_code_alone(self):
        entries = ugs_blocked.blocked_lines(ledger_with(("language", "!", "some_new_code")), "R01", 1)
        self.assertEqual(entries[0]["reason"], "")
        self.assertEqual(entries[0]["file"], "loop-1/R01/language.json")

    def test_assemble_points_at_the_loop_folder_not_at_one_file(self):
        entries = ugs_blocked.blocked_lines(ledger_with(("assemble", "!", "error=OSError")), "R01", 1)
        self.assertEqual(entries[0]["file"], "loop-1/R01/")

    def test_a_figure_line_points_at_the_figures_file(self):
        text = add_report(new_ledger("Test Ledger"), "R01", ["I01"])
        text = add_figures(text, "R01", ["F1"])
        text = set_mark(text, "R01", "figure F1", "!", "not_run")
        entries = ugs_blocked.blocked_lines(text, "R01", 2)
        self.assertEqual(entries[0]["file"], "loop-2/R01/figures.json")

    def test_done_and_open_lines_are_not_listed(self):
        text = ledger_with(("grade I01", "x", None))
        self.assertEqual(ugs_blocked.blocked_lines(text, "R01", 1), [])

    def test_another_report_is_not_listed(self):
        text = add_report(ledger_with(("grade I01", "!", "not_run")), "R02", ["I01"])
        self.assertEqual({e["label"] for e in ugs_blocked.blocked_lines(text, "R02", 1)}, set())

    def test_every_prefix_of_the_table_has_text_and_every_file_is_a_name(self):
        table = json.loads((Path(ugs_blocked.__file__).resolve().parent.parent / "assets"
                            / "blocked_reasons.json").read_text(encoding="utf-8"))
        self.assertTrue(table["provenance"])
        self.assertTrue(all(r["prefix"] and r["text"] for r in table["reasons"]))
        self.assertTrue(all("/" not in name and "\\" not in name for name in table["files"].values()))

    def test_every_section_code_tells_the_professor_how_to_give_the_item_a_heading(self):
        # Plan 41 (2026-12-07): the remedy of a section block is `sections --assign` then `--retry-blocked`, not a new locate.
        table = json.loads((Path(ugs_blocked.__file__).resolve().parent.parent / "assets"
                            / "blocked_reasons.json").read_text(encoding="utf-8"))
        texts = {r["prefix"]: r["text"] for r in table["reasons"] if r["prefix"].startswith("section_")}
        self.assertEqual(set(texts), {"section_too_large", "section_not_found", "section_conflict", "section_invalid",
                                      "section_pages_missing"})
        for code in ("section_not_found", "section_conflict", "section_invalid", "section_pages_missing"):
            self.assertIn("sections --assign", texts[code], code)
            self.assertNotIn("locate the sections again", texts[code], code)

    def test_a_missing_table_is_a_named_error(self):
        with self.assertRaises(ugs_blocked.BlockedTableError) as caught:
            ugs_blocked.load_table(Path("does-not-exist.json"))
        self.assertIn("does-not-exist.json", str(caught.exception))


class TestFormat(unittest.TestCase):

    def test_a_line_holds_the_report_the_label_the_code_the_reason_and_the_file(self):
        entry = {"label": "grade I01", "note": "error=ValueError", "reason": "boom reason", "file": "loop-1/R01/grade.json"}
        line = ugs_blocked.format_entry("R01", entry)
        for part in ("R01", "blocked", "grade I01", "error=ValueError", "boom reason", "loop-1/R01/grade.json"):
            self.assertIn(part, line)

    def test_an_unknown_code_prints_no_empty_reason(self):
        entry = {"label": "language", "note": "some_new_code", "reason": "", "file": "loop-1/R01/language.json"}
        line = ugs_blocked.format_entry("R01", entry)
        self.assertNotIn("()", line)
        self.assertNotIn(" - :", line)


class TestRaisedIn(unittest.TestCase):

    def test_it_names_the_file_and_the_line_and_never_the_message(self):
        try:
            raise ValueError("SECRET MARKER SENTENCE of the report")
        except ValueError as exc:
            where = ugs_blocked.raised_in(exc)
        self.assertRegex(where, r"^test_ugs_blocked\.py:\d+$")
        self.assertNotIn("SECRET", where)

    def test_an_exception_with_no_traceback_gives_an_empty_place(self):
        self.assertEqual(ugs_blocked.raised_in(ValueError("x")), "")


if __name__ == "__main__":
    unittest.main()
