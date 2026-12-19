# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-06

"""
md_tables - repair the Markdown tables that pymupdf4llm writes for a merged header cell (2026-12-06, owner request).

pymupdf4llm copies the text of a merged header cell into every column the cell spans (`helpers/utils.py`,
`table_to_markdown`), so a table of contents held in one cell of four columns appeared four times on its page. The
first copy is the cell, the others are not in the PDF. This module keeps the first and empties the others. Only the
header row is touched: the body rows are data, where two neighbouring cells can legitimately be equal.
"""
import re
from typing import List, Tuple

SEPARATOR_ROW = re.compile(r"^\|?[\s:\-|]+\|?$")
UNESCAPED_BAR = re.compile(r"(?<!\\)\|")


def _split_row(line: str) -> List[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The cells of a Markdown table row, as written, without the outer bars.

    Inputs:
        line (str): one row, such as `|a|b|` (an escaped bar `\\|` is not a column break).

    Outputs:
        cells (List[str]): the text between the bars, spaces kept.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    inner = line[1:] if line.startswith("|") else line
    if inner.endswith("|") and not inner.endswith("\\|"):
        inner = inner[:-1]
    return UNESCAPED_BAR.split(inner)


def _is_separator(line: str) -> bool:
    """True for the `|---|---|` row that follows the header of a Markdown table."""
    return bool(line.strip()) and "-" in line and bool(SEPARATOR_ROW.match(line.strip()))


def _collapse_header(line: str) -> Tuple[str, int]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Keep the first cell of every run of identical non-empty neighbouring cells of a header row, and empty the
        others.

    Inputs:
        line (str): the header row.

    Outputs:
        pair (tuple): the repaired row, and the number of cells emptied.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    cells = _split_row(line)
    emptied = 0
    for index in range(len(cells) - 1, 0, -1):
        if cells[index].strip() and cells[index].strip() == cells[index - 1].strip():
            cells[index] = ""
            emptied += 1
    if not emptied:
        return line, 0
    return "|" + "|".join(cells) + "|", emptied


def _repair(markdown: str) -> Tuple[str, int]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Repair every table header of a Markdown text and count the cells emptied.

    Details:
        A header is a line that starts with a bar and is followed by a separator row. The line endings of the text
        are kept as they are.

    Inputs:
        markdown (str): the text of a page.

    Outputs:
        pair (tuple): the repaired text, and the number of cells emptied.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    lines = markdown.split("\n")
    total = 0
    for index in range(len(lines) - 1):
        raw = lines[index]
        text = raw.rstrip("\r")
        if text.startswith("|") and _is_separator(lines[index + 1].rstrip("\r")):
            fixed, emptied = _collapse_header(text)
            if emptied:
                lines[index] = fixed + raw[len(text):]
                total += emptied
    return "\n".join(lines), total


def collapse_merged_headers(markdown: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Repair the tables of a page text: a header cell copied into several columns is kept once.

    Inputs:
        markdown (str): the text of a page, as pymupdf4llm wrote it.

    Outputs:
        text (str): the same text, with the copies of each merged header cell emptied; idempotent.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    return _repair(markdown)[0]


def count_merged_header_copies(markdown: str) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        How many header cells collapse_merged_headers would empty in a text.

    Inputs:
        markdown (str): the text of a page.

    Outputs:
        count (int): the number of copies.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    return _repair(markdown)[1]
