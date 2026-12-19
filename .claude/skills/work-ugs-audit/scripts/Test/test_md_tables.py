# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-06

"""
Offline tests of md_tables.py (2026-12-06, owner request): pymupdf4llm copies the text of a merged header cell into
every column the cell spans, so the table of contents of a page appeared four times in four columns. The converter
output is repaired before anything reads it. Fictitious text only (R34).
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import md_tables

TOC = "Chapter one 1 Chapter two 5 Chapter three 9"


def table(header, *rows):
    """A Markdown table with the given header cells and body rows."""
    width = len(header)
    lines = ["|" + "|".join(header) + "|", "|" + "|".join(["---"] * width) + "|"]
    lines += ["|" + "|".join(row) + "|" for row in rows]
    return "\n".join(lines)


class TestCollapseMergedHeaders(unittest.TestCase):

    def test_a_header_copied_into_four_columns_is_kept_once(self):
        source = table([TOC] * 4, ["a", "b", "c", "d"])
        result = md_tables.collapse_merged_headers(source)
        self.assertEqual(result, table([TOC, "", "", ""], ["a", "b", "c", "d"]))
        self.assertEqual(result.count(TOC), 1)

    def test_the_separator_and_the_body_are_left_as_they_were(self):
        source = table([TOC, TOC], ["x", "x"], ["y", "y"])
        result = md_tables.collapse_merged_headers(source)
        self.assertEqual(result.splitlines()[1:], source.splitlines()[1:])

    def test_a_header_with_different_cells_is_unchanged(self):
        source = table(["Name", "Value", "Unit"], ["a", "1", "m"])
        self.assertEqual(md_tables.collapse_merged_headers(source), source)

    def test_identical_cells_that_are_not_neighbours_are_unchanged(self):
        source = table(["Name", "Value", "Name"], ["a", "1", "b"])
        self.assertEqual(md_tables.collapse_merged_headers(source), source)

    def test_empty_neighbouring_cells_are_not_a_copy(self):
        source = table(["", "", "Value"], ["a", "b", "c"])
        self.assertEqual(md_tables.collapse_merged_headers(source), source)

    def test_two_runs_of_copies_in_one_header_are_each_kept_once(self):
        source = table(["One", "One", "Two", "Two", "Two"], ["a", "b", "c", "d", "e"])
        self.assertEqual(md_tables.collapse_merged_headers(source),
                         table(["One", "", "Two", "", ""], ["a", "b", "c", "d", "e"]))

    def test_a_body_row_with_identical_neighbours_is_unchanged(self):
        # "Oui | Oui" in the body is data, not a merged cell: only the header repeats a merged cell.
        source = table(["Question", "A", "B"], ["Q1", "Oui", "Oui"])
        self.assertEqual(md_tables.collapse_merged_headers(source), source)

    def test_a_line_that_starts_with_a_bar_but_is_no_table_is_unchanged(self):
        source = "| note | note |\nsome prose follows"
        self.assertEqual(md_tables.collapse_merged_headers(source), source)

    def test_the_text_around_the_table_is_kept(self):
        source = "Intro line\n\n" + table([TOC, TOC], ["a", "b"]) + "\n\nClosing line\n"
        result = md_tables.collapse_merged_headers(source)
        self.assertTrue(result.startswith("Intro line\n\n"))
        self.assertTrue(result.endswith("\n\nClosing line\n"))

    def test_every_table_of_a_page_is_repaired(self):
        source = table(["A one", "A one"], ["1", "2"]) + "\n\nbetween\n\n" + table(["B one", "B one"], ["3", "4"])
        result = md_tables.collapse_merged_headers(source)
        self.assertEqual(result.count("A one"), 1)
        self.assertEqual(result.count("B one"), 1)

    def test_an_escaped_bar_inside_a_cell_is_not_a_column_break(self):
        source = table(["a\\|b", "a\\|b"], ["1", "2"])
        self.assertEqual(md_tables.collapse_merged_headers(source), table(["a\\|b", ""], ["1", "2"]))

    def test_the_repair_is_idempotent(self):
        once = md_tables.collapse_merged_headers(table([TOC] * 3, ["a", "b", "c"]))
        self.assertEqual(md_tables.collapse_merged_headers(once), once)

    def test_a_text_with_no_table_is_returned_as_it_is(self):
        self.assertEqual(md_tables.collapse_merged_headers("Just prose.\nTwo lines."), "Just prose.\nTwo lines.")

    def test_the_line_endings_are_kept(self):
        source = table([TOC, TOC], ["a", "b"]).replace("\n", "\r\n")
        result = md_tables.collapse_merged_headers(source)
        self.assertNotIn("\r\r", result)
        self.assertEqual(result.count("\r\n"), source.count("\r\n"))


class TestCountCollapsed(unittest.TestCase):

    def test_the_number_of_emptied_cells_is_reported(self):
        source = table([TOC] * 4, ["a", "b", "c", "d"])
        self.assertEqual(md_tables.count_merged_header_copies(source), 3)

    def test_a_clean_table_reports_none(self):
        self.assertEqual(md_tables.count_merged_header_copies(table(["A", "B"], ["1", "2"])), 0)


if __name__ == "__main__":
    unittest.main()
