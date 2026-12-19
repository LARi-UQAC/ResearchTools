# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
sentence_split - cut a report text into sentences and tell whether a sentence is one (2026-12-08, owner order).

Stage: assembly and grading. The owner's rule: every citation (a reference, a figure, a table) must stand in at least
one sentence, whichever it is. A sentence is a run of words that ends the way a sentence ends and holds a minimum of
words (checks.min_sentence_words). Nothing here reads a file and nothing keeps text: the callers keep counts only.
"""

import re
from typing import Callable, List, Optional

# A sentence end followed by a space. A decimal point is not followed by a space, so 3.5 is never cut.
SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+")
WORD_RE = re.compile(r"[^\W\d_]{2,}")
# Lines that are never sentences: a markdown heading, a table row, a picture mark.
SKIP_PREFIXES = ("#", "|", "**==>", "==>")
BULLET_RE = re.compile(r"^\s*(?:[-*•]\s+)")
EMPHASIS_RE = re.compile(r"[*_]{1,3}")
TABLE_SEPARATOR_RE = re.compile(r"^\|[\s:|-]+\|?$")


def _ends_with_abbreviation(piece: str, forms: set) -> bool:
    """
    Purpose: Tell whether a piece of text ends on an abbreviation of the list, so its period does not end a sentence.
    Details: A single letter or a number before a period is not treated as an abbreviation: "Figure 1." and
        "l'annexe A." end sentences.
    Inputs:
        piece: str - the text up to a candidate sentence end.
        forms: set - the abbreviations ending in a period, in lower case ("et al.", "fig.").
    Outputs:
        bool - True when the last word of the piece is one of them.
    Raises:
        None.
    """
    words = piece.split()
    if not words:
        return False
    last = words[-1].casefold()
    if last in forms:
        return True
    return len(words) > 1 and (" ".join(words[-2:]).casefold() in forms)


def split_sentences(text: str, abbreviations: List[str]) -> List[str]:
    """
    Purpose: Cut one paragraph into sentences.
    Details: A period after an abbreviation of the list (et al., fig.) does not end a sentence.
    Inputs:
        text: str - one paragraph, its lines already joined with spaces.
        abbreviations: List[str] - the abbreviations ending in a period (citation_rules.json).
    Outputs:
        List[str] - the sentences, stripped, none empty.
    Raises:
        None.
    """
    forms = {item.casefold() for item in abbreviations}
    sentences: List[str] = []
    current = ""
    for piece in SENTENCE_END_RE.split(text.strip()):
        current = f"{current} {piece}".strip() if current else piece
        if _ends_with_abbreviation(current, forms):
            continue
        sentences.append(current)
        current = ""
    if current:
        sentences.append(current)
    return [sentence.strip() for sentence in sentences if sentence.strip()]


def count_words(sentence: str) -> int:
    """
    Purpose: Count the words of a sentence: runs of at least two letters, so a number or a bracket is no word.
    Inputs:
        sentence: str - the sentence.
    Outputs:
        int - the number of words.
    Raises:
        None.
    """
    return len(WORD_RE.findall(sentence))


def is_adequate(sentence: str, min_words: int) -> bool:
    """
    Purpose: Tell whether a text is a sentence: it holds at least min_words words.
    Inputs:
        sentence: str - the sentence.
        min_words: int - the minimum of words (checks.min_sentence_words).
    Outputs:
        bool - True when it holds enough words.
    Raises:
        None.
    """
    return count_words(sentence) >= min_words


def body_sentences(text: str, abbreviations: List[str], skip_line: Optional[Callable[[str], bool]] = None,
                   keep_table_cells: bool = False) -> List[str]:
    """
    Purpose: Cut the body text of a report into sentences, leaving out what is no running text.
    Details: Paragraphs are separated by blank lines and their lines are joined. A heading, a table row and a picture
        mark are skipped and also end the paragraph before them. Emphasis marks and a list bullet are removed.
    Inputs:
        text: str - the body text of the report.
        abbreviations: List[str] - the abbreviations ending in a period.
        skip_line: Optional[Callable[[str], bool]] - a line this test accepts is left out like a heading (the caption
            of a figure or a table is a title, not running text).
        keep_table_cells: bool - when True each cell of a table row is a unit of its own instead of being skipped,
            for the references, which may be cited in a table cell (a separator row is still skipped).
    Outputs:
        List[str] - the sentences, in order.
    Raises:
        None.
    """
    sentences: List[str] = []
    paragraph: List[str] = []

    def flush() -> None:
        if paragraph:
            sentences.extend(split_sentences(" ".join(paragraph), abbreviations))
            paragraph.clear()

    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            flush()
            continue
        if keep_table_cells and line.startswith("|"):
            flush()
            if not TABLE_SEPARATOR_RE.match(line):
                for cell in line.strip("|").split("|"):
                    cell = EMPHASIS_RE.sub("", cell).strip()
                    if cell:
                        sentences.extend(split_sentences(cell, abbreviations))
            continue
        if line.startswith(SKIP_PREFIXES) or (skip_line is not None and skip_line(line)):
            flush()
            continue
        if BULLET_RE.match(line):
            flush()
            line = BULLET_RE.sub("", line)
        paragraph.append(EMPHASIS_RE.sub("", line).strip())
    flush()
    return sentences
