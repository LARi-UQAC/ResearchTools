# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-14

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from ugs_ledger import (add_step_line,
    LedgerError,
    MARKS,
    new_ledger,
    add_report,
    add_figures,
    parse,
    set_mark,
    first_open,
    counts,
    reopen_all,
    reopen_report,
    add_note,
    read,
    write,
)


class TestUgsLedger(unittest.TestCase):

    def test_add_report_writes_the_step_lines_in_order(self):
        text = new_ledger("Test Ledger")
        text = add_report(text, "R01", ["I01", "I02"])
        parsed = parse(text)
        labels = [p["label"] for p in parsed]
        expected = ["prepare", "grade I01", "grade I02", "language", "figures", "audit", "review", "assemble"]
        self.assertEqual(labels, expected)
        self.assertTrue(all(p["mark"] == " " for p in parsed))

    def test_add_report_twice_changes_nothing(self):
        text = new_ledger("Test Ledger")
        text1 = add_report(text, "R01", ["I01"])
        text2 = add_report(text1, "R01", ["I02"])
        self.assertEqual(text1, text2)

    def test_a_report_id_that_begins_another_id_is_still_added(self):
        text = add_report(new_ledger("Test Ledger"), "R10", ["I01"])
        text = add_report(text, "R1", ["I01"])
        self.assertEqual([l for l in text.splitlines() if l.startswith("## R")], ["## R10", "## R1"])
        self.assertEqual(text.count("- [ ] prepare"), 2)

    def test_add_figures_after_the_figures_line_and_not_twice(self):
        text = new_ledger("Test Ledger")
        text = add_report(text, "R01", ["I01"])
        text = add_figures(text, "R01", ["F01", "F02"])
        parsed = parse(text)
        labels = [p["label"] for p in parsed]
        self.assertEqual(labels, ["prepare", "grade I01", "language", "figures", "figure F01", "figure F02", "audit", "review", "assemble"])
        
        text2 = add_figures(text, "R01", ["F01"])
        self.assertEqual(text, text2)

    def test_parse_reads_marks_and_notes(self):
        text = new_ledger("Test Ledger")
        text = add_report(text, "R01", ["I01"])
        text = set_mark(text, "R01", "grade I01", "x", "note 1")
        parsed = parse(text)
        self.assertEqual(parsed[1]["mark"], "x")
        self.assertEqual(parsed[1]["note"], "note 1")

    def test_set_mark_changes_exactly_one_line(self):
        text = new_ledger("Test Ledger")
        text = add_report(text, "R01", ["I01"])
        text = add_report(text, "R02", ["I01"])
        text = set_mark(text, "R01", "grade I01", "x")
        parsed = parse(text)
        self.assertEqual(parsed[1]["mark"], "x")
        self.assertEqual(parsed[4]["mark"], " ")

    def test_unknown_label_report_or_mark_raises(self):
        text = new_ledger("Test Ledger")
        text = add_report(text, "R01", ["I01"])
        with self.assertRaises(LedgerError):
            set_mark(text, "R01", "unknown", "x")
        with self.assertRaises(LedgerError):
            set_mark(text, "R02", "grade I01", "x")
        with self.assertRaises(LedgerError):
            set_mark(text, "R01", "grade I01", "y")

    def test_note_with_accents_newline_or_61_characters_is_refused(self):
        text = new_ledger("Test Ledger")
        text = add_report(text, "R01", ["I01"])
        with self.assertRaises(LedgerError):
            set_mark(text, "R01", "grade I01", "x", "accent é")
        with self.assertRaises(LedgerError):
            set_mark(text, "R01", "grade I01", "x", "line1\nline2")
        with self.assertRaises(LedgerError):
            set_mark(text, "R01", "grade I01", "x", "a" * 61)

    def test_first_open_follows_file_order(self):
        text = new_ledger("Test Ledger")
        text = add_report(text, "R01", ["I01"])
        text = add_report(text, "R02", ["I01"])
        text = set_mark(text, "R02", "prepare", "x")
        self.assertEqual(first_open(text), ("R01", "prepare"))

    def test_first_open_is_none_when_nothing_is_open(self):
        text = new_ledger("Test Ledger")
        text = add_report(text, "R01", ["I01"])
        for line in parse(text):
            text = set_mark(text, "R01", line["label"], "x")
        self.assertIsNone(first_open(text))

    def test_a_step_line_is_added_before_another_once_and_only_for_a_known_report(self):
        text = add_report(new_ledger("Test Ledger"), "R01", ["I01"]).replace("- [ ] review\n", "")
        added = add_step_line(text, "R01", "review", "assemble")
        self.assertEqual([p["label"] for p in parse(added)][-3:], ["audit", "review", "assemble"])
        self.assertEqual(add_step_line(added, "R01", "review", "assemble"), added)  # twice changes nothing
        self.assertEqual(add_step_line(text, "R09", "review", "assemble"), text)  # unknown report
        self.assertEqual(add_step_line(text, "R01", "review", "nothing"), text)  # unknown line to go before

    def test_counts(self):
        text = new_ledger("Test Ledger")
        text = add_report(text, "R01", ["I01"])
        text = set_mark(text, "R01", "prepare", "x")
        text = set_mark(text, "R01", "grade I01", "!")
        c = counts(text)
        self.assertEqual(c["done"], 1)
        self.assertEqual(c["blocked"], 1)
        self.assertEqual(c["open"], 5)

    def test_reopen_all_keeps_the_named_labels(self):
        text = new_ledger("Test Ledger")
        text = add_report(text, "R01", ["I01"])
        text = set_mark(text, "R01", "prepare", "x", "note")
        text = set_mark(text, "R01", "grade I01", "x")
        text = reopen_all(text, ["prepare"])
        parsed = parse(text)
        self.assertEqual(parsed[0]["mark"], "x")
        self.assertEqual(parsed[0]["note"], "note")
        self.assertEqual(parsed[1]["mark"], " ")
        self.assertIsNone(parsed[1]["note"])

    def test_add_note_is_checked_like_a_note(self):
        text = new_ledger("Test Ledger")
        text = add_note(text, "valid note")
        self.assertIn("valid note", text)
        with self.assertRaises(LedgerError):
            add_note(text, "invalid é")

    def test_write_is_atomic_and_read_round_trips(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "ledger.md"
            text = new_ledger("Test Ledger")
            write(path, text)
            self.assertEqual(read(path), text)


class TestFiguresLineAnyMark(unittest.TestCase):
    """Review fix: a new figure id is added even when the figures line was already settled by an earlier run."""

    def test_a_new_figure_is_added_when_the_figures_line_is_done(self):
        from ugs_ledger import add_report, add_figures, set_mark
        text = add_report("", "R01", ["grade I01", "figures"])
        text = set_mark(text, "R01", "figures", "x")
        text = add_figures(text, "R01", ["F1", "T-i03"])
        self.assertIn("- [ ] figure T-i03", text)
        self.assertIn("- [ ] figure F1", text)

    def test_a_new_figure_is_added_when_the_figures_line_is_blocked(self):
        from ugs_ledger import add_report, add_figures, set_mark
        text = add_report("", "R01", ["grade I01", "figures"])
        text = set_mark(text, "R01", "figures", "!", "error")
        text = add_figures(text, "R01", ["T-i03"])
        self.assertIn("- [ ] figure T-i03", text)


class FigureLinesNoDuplicateTest(unittest.TestCase):
    """Review 2.2: an id already on a line with any mark is never inserted again; the scan stops at its report."""

    def _figure_lines(self, text, report_id):
        lines, inside = [], False
        for line in text.splitlines():
            if line.startswith("## "):
                inside = line.strip() == f"## {report_id}"
            elif inside and line.startswith("- [") and " figure " in line:
                lines.append(line)
        return lines

    def test_every_mark_of_an_existing_figure_blocks_a_second_line(self):
        from ugs_ledger import add_report, add_figures, set_mark
        text = add_report("", "R01", ["grade I01", "figures"])
        text = set_mark(text, "R01", "figures", "x")
        text = add_figures(text, "R01", ["F1", "F2", "F3", "F4"])
        text = set_mark(text, "R01", "figure F1", "x")
        text = set_mark(text, "R01", "figure F2", "!", "error")
        text = add_figures(text, "R01", ["F1", "F2", "F3", "F4", "F5"])
        self.assertEqual(self._figure_lines(text, "R01"),
                         ["- [ ] figure F5", "- [x] figure F1", "- [!] figure F2 - error", "- [ ] figure F3", "- [ ] figure F4"])

    def test_an_id_of_another_report_does_not_block_this_report(self):
        from ugs_ledger import add_report, add_figures, set_mark
        text = add_report("", "R01", ["figures"])
        text = set_mark(text, "R01", "figures", "x")
        text = add_figures(text, "R01", ["F1"])
        text = add_report(text, "R02", ["figures"])
        text = set_mark(text, "R02", "figures", "x")
        text = add_figures(text, "R02", ["F1"])
        self.assertEqual(self._figure_lines(text, "R02"), ["- [ ] figure F1"])


class TestReopenReport(unittest.TestCase):
    """A loop is tried again for one report: its lines return to open, the others stay (2026-12-18)."""

    def ledger(self):
        text = new_ledger("L")
        for report_id in ("R01", "R02"):
            text = add_report(text, report_id, ["I01"])
            for label in ("prepare", "grade I01", "language"):
                text = set_mark(text, report_id, label, "x", "carried" if label == "language" else None)
        return set_mark(text, "R01", "figures", "!", "vision_not_ok")

    def test_the_lines_of_the_report_are_reopened_except_the_kept_ones(self):
        text, count = reopen_report(self.ledger(), "R01", ["prepare"])
        marks = {(s["report_id"], s["label"]): s["mark"] for s in parse(text)}
        self.assertEqual((marks[("R01", "prepare")], marks[("R01", "grade I01")], marks[("R01", "language")],
                          marks[("R01", "figures")]), ("x", " ", " ", " "))
        self.assertEqual(count, 3)

    def test_the_other_report_is_untouched(self):
        text, _ = reopen_report(self.ledger(), "R01", ["prepare"])
        marks = {(s["report_id"], s["label"]): s["mark"] for s in parse(text)}
        self.assertEqual(marks[("R02", "grade I01")], "x")
        self.assertIn("- [x] language - carried", text)

    def test_the_notes_of_a_reopened_line_are_dropped(self):
        text, _ = reopen_report(self.ledger(), "R01", ["prepare"])
        self.assertNotIn("vision_not_ok", text)

    def test_an_unknown_report_is_refused(self):
        with self.assertRaises(LedgerError):
            reopen_report(self.ledger(), "R09", ["prepare"])


if __name__ == "__main__":
    unittest.main()
