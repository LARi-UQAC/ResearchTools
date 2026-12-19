# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-06

"""
page_check - compare, page by page, the characters of the PDF with the characters of its converted Markdown
(2026-12-06, owner request, after a table of 3417 PDF characters became a page of 178541).

A converted page far longer than its PDF text is almost always a conversion fault (a merged table cell copied into
every cell, a repeated block), and one far shorter has lost text. The comparison needs no model: it counts the
non-whitespace characters of both sides. It holds page numbers and counts only, never a word of a report.
"""
from pathlib import Path
from typing import Any, Dict, List, Set


def text_chars(text: str) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        The number of characters of a text that are not whitespace, so a layout space or a newline does not count.

    Inputs:
        text (str): the text.

    Outputs:
        count (int): the non-whitespace characters.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    return sum(1 for char in text if not char.isspace())


def pdf_page_chars(pdf_file: Path) -> List[int]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The non-whitespace characters of the text layer of each page of a PDF, page 1 first.

    Inputs:
        pdf_file (Path): the PDF.

    Outputs:
        counts (List[int]): one count per page.

    Raises:
        OSError, RuntimeError: PyMuPDF cannot open the file (the caller turns it into a named refusal).
    --------------------------------------------------------------------------
    """
    import fitz
    with fitz.open(str(pdf_file)) as doc:
        return [text_chars(page.get_text()) for page in doc]


def check_pages(pdf_chars: List[int], md_texts: List[str], skip: Set[int], low_ratio: float, high_ratio: float,
                min_pdf_chars: int) -> List[Dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        List the pages whose Markdown holds far more or far fewer characters than the PDF text of the same page.

    Details:
        A page with fewer than min_pdf_chars characters in the PDF is not compared (a scanned page repaired by OCR,
        a page that is one title): the PDF count says nothing there. A skipped page (excluded from the grading, its
        text replaced by a marker) is not compared either. A ratio exactly at a limit passes.

    Inputs:
        pdf_chars (List[int]): the PDF characters of each page, page 1 first.
        md_texts (List[str]): the final Markdown of each page, in the same order.
        skip (Set[int]): 1-based pages not to compare.
        low_ratio (float): the Markdown over PDF ratio below which a page is too short.
        high_ratio (float): the ratio above which a page is too long.
        min_pdf_chars (int): the fewest PDF characters that make the ratio meaningful.

    Outputs:
        warnings (List[dict]): `page`, `kind` (`too_long` or `too_short`), `pdf_chars`, `md_chars` and `ratio`.

    Raises:
        ValueError: there are more Markdown pages than PDF pages.
    --------------------------------------------------------------------------
    """
    if len(md_texts) > len(pdf_chars):
        raise ValueError("the Markdown has more pages than the PDF")
    warnings: List[Dict[str, Any]] = []
    for number, text in enumerate(md_texts, start=1):
        pdf = pdf_chars[number - 1]
        if number in skip or pdf < min_pdf_chars:
            continue
        md = text_chars(text)
        ratio = md / pdf
        if ratio > high_ratio:
            kind = "too_long"
        elif ratio < low_ratio:
            kind = "too_short"
        else:
            continue
        warnings.append({"page": number, "kind": kind, "pdf_chars": pdf, "md_chars": md, "ratio": round(ratio, 2)})
    return warnings


def warning_text(report_id: str, warning: Dict[str, Any]) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        One terminal line for a page that failed the comparison.

    Inputs:
        report_id (str): the report id.
        warning (dict): one item of check_pages.

    Outputs:
        line (str): ids and numbers only.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    cause = ("the Markdown is much longer than the PDF page: a table or a block was probably copied several times"
             if warning["kind"] == "too_long" else
             "the Markdown is much shorter than the PDF page: text was probably lost")
    return (f"{report_id} page {warning['page']}: {warning['md_chars']} characters in the Markdown for "
            f"{warning['pdf_chars']} in the PDF (ratio {warning['ratio']}); {cause}")
