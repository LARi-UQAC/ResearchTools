#!/usr/bin/env python3
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-10-08

"""Search a reference list FIRST for keyword matches (professor-expertise-finder).

The optional reference file (Excel or CSV, e.g. a national reviewers list)
is expected to carry, in any layout the parser can find:
  - a reviewer/professor name column ("External Reviewer Name", "Name",
    "Nom", "Professor", ...)
  - institution and department columns
  - an "Areas of Expertise / Domaines de compétence" column
  - optionally language-capability columns (Read/Write/Speak English /
    French, marked X) and an availability column ("Not available this
    year / Non disponible cette année")

The header row is located by searching for a name-like header cell, so
title/blank rows above the real header (common in such exports) are fine.

Usage:
  python3 file_search.py --file reviewers.xlsx --terms terms.txt --out matches.csv
  python3 file_search.py --file reviewers.xlsx --terms "computer vision, surface inspection"
  python3 file_search.py --file reviewers.xlsx --terms terms.txt --out matches.csv --dry-run

Output CSV columns: name, institution, department, areas_of_expertise,
matched_terms, match_count, languages_declared, availability.
Sorted by match_count descending. This is a shortlist for the web phase,
not a result: affiliation, email, articles and the /5 score are always
established on the web afterwards.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

from pef_common import atomic_open, load_column_hints, norm

_HINTS = load_column_hints("file_search")
NAME_HINTS = _HINTS["name_hints"]
EXPERTISE_HINTS = _HINTS["expertise_hints"]
INSTITUTION_HINTS = _HINTS["institution_hints"]
DEPARTMENT_HINTS = _HINTS["department_hints"]
AVAILABILITY_HINTS = _HINTS["availability_hints"]
# Both phrases SKILL.md documents ("Not available this year / Non disponible
# cette annee") must be recognized - a French-only export used to surface an
# unavailable professor as a plain candidate (2026-10-08, third code-review
# round: only the English phrase was checked).
NOT_AVAILABLE_PHRASES = _HINTS["not_available_phrases"]

OUTPUT_FIELDS = ["name", "institution", "department", "areas_of_expertise",
                  "matched_terms", "match_count", "languages_declared",
                  "availability"]


def read_grid(path: Path) -> list[list[str]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read a reference file into a plain string grid, from either Excel
        or CSV.

    Inputs:
        path (Path): a .xlsx/.xlsm or .csv file.

    Outputs:
        grid (list[list[str]]): one list of cell strings per row.
    --------------------------------------------------------------------------
    """
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook

        # Closed explicitly: `read_only=True` still opens a file handle that
        # Windows keeps locked until garbage collection runs, which is not
        # deterministic (2026-10-09 review finding - open without close).
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            return [["" if c is None else str(c) for c in row]
                    for row in wb.active.iter_rows(values_only=True)]
        finally:
            wb.close()
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return [list(r) for r in csv.reader(fh)]


def find_header(grid: list[list[str]]) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Locate the header row among possible title/blank rows above it.

    Inputs:
        grid (list[list[str]]): the file's rows, as read by read_grid.

    Outputs:
        index (int): the 0-based row index of the header.

    Raises:
        ValueError: no row carries both a name-like and an expertise-like
            header cell.
    --------------------------------------------------------------------------
    """
    # A row must carry a name-like cell AND an expertise-like cell, AT
    # DIFFERENT CELL INDICES - a lone "external reviewer" prefix used to
    # also accept a plain TITLE row whose ONE cell carries both phrases
    # ("External reviewers - areas of expertise 2026"), contradicting this
    # function's own docstring (2026-10-09 review, round 6: has_name and
    # has_expertise were both `any()` over the SAME cells, so one cell
    # could satisfy both at once).
    #
    # The name-cell test matches NAME_HINTS (data, R6) as a SUBSTRING, like
    # col_index()'s own fallback - an EXACT-only match was tried in an
    # earlier round (2026-10-15 review, L1, to stop a title cell merely
    # mentioning a program name from passing as a header) and reverted the
    # same day: it was confirmed, by actually calling find_header(), to
    # reject real headers this skill must accept - "Nom du réviseur"
    # (contains "nom" but is not EXACTLY "nom"), "Full Name", "Professor
    # Name", and "External Reviewer's Name" (its apostrophe breaks the
    # exact phrase "external reviewer name" into "external reviewer s
    # name", matched only by the bare "name" substring). The L1 risk this
    # reopens is accepted as narrow, exactly as the finding that raised it
    # judged: it needs a title cell to ALSO contain the exact phrase
    # "areas of expertise" or "domaines de competence" at a DIFFERENT
    # index, not merely a casual mention of a name.
    for i, row in enumerate(grid):
        cells = [norm(c) for c in row]
        name_idx = next((j for j, cell in enumerate(cells)
                         if any(h in cell for h in NAME_HINTS)), None)
        expertise_idx = next((j for j, cell in enumerate(cells) if
                              "areas of expertise" in cell
                              or "domaines de competence" in cell), None)
        if name_idx is not None and expertise_idx is not None and name_idx != expertise_idx:
            return i
    raise ValueError("header row not found (no name + expertise columns)")


def col_index(header: list[str], hints: list[str],
               exclude: frozenset[int] = frozenset()) -> int | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find a header cell matching one of a set of candidate column-name
        hints, preferring a cell that matches a hint EXACTLY over one that
        merely contains it as a substring.

    Inputs:
        header (list[str]): the header row's raw cells.
        hints (list[str]): candidate substrings, in priority order.
        exclude (frozenset[int]): column indices already claimed by
            another field (e.g. institution/department/availability),
            never returned here.

    Outputs:
        index (int | None): the matching column's 0-based index, or None.

    Details:
        Exact match first (across every hint, before any substring match)
        fixes a real collision (2026-10-08, third code-review round): the
        French name hint "nom d" is a substring of "Nom de l'établissement"
        (institution), so a plain "Nom" column could lose to the
        institution column under pure substring/hint-order matching. A
        header reading exactly "Nom" matches the "nom" hint exactly and
        wins regardless of hint order or which column comes first; `main`
        additionally resolves institution/department/availability BEFORE
        name/expertise and excludes their columns here, so even a
        substring-only collision on a less literal header is still ruled
        out.
    --------------------------------------------------------------------------
    """
    cells = [norm(c) for c in header]
    for hint in hints:
        for i, cell in enumerate(cells):
            if i not in exclude and cell == hint:
                return i
    for hint in hints:
        for i, cell in enumerate(cells):
            if i not in exclude and hint in cell:
                return i
    return None


def language_columns(header: list[str]) -> list[tuple[int, str]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find every Read/Write/Speak x English/French column in the header.

    Inputs:
        header (list[str]): the header row's raw cells.

    Outputs:
        columns (list[tuple[int, str]]): (column index, label) pairs,
            e.g. (4, "read EN").

    Known limitation (declined, 2026-10-02 code review): only English and
    French are recognized. A reference file declaring a third language
    (e.g. "Write Spanish" for a worldwide search) has that column silently
    ignored rather than reported - this skill's professors are presumed
    EN/FR in Workflow 6c for the same reason, and generalizing to arbitrary
    language names would need a maintained language-name table this skill
    does not otherwise carry. Not fixed here; flagged for the professor to
    decide whether a third language is worth that table.
    --------------------------------------------------------------------------
    """
    out = []
    for i, cell in enumerate(header):
        c = norm(cell)
        lang = "EN" if "english" in c or "anglais" in c else \
               "FR" if "french" in c or "francais" in c else None
        skill = "read" if c.startswith("read") or c.startswith("lire") else \
                "write" if c.startswith("write") or c.startswith("ecrire") else \
                "speak" if c.startswith("speak") or c.startswith("parler") else None
        if lang and skill:
            out.append((i, f"{skill} {lang}"))
    return out


def get(row: list[str], idx: int | None) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read one cell of a data row by (possibly absent) column index.

    Inputs:
        row (list[str]): one data row.
        idx (int | None): the column index, or None when the column was
            not found in the header.

    Outputs:
        value (str): the trimmed cell value, or "" when idx is None or out
            of range.
    --------------------------------------------------------------------------
    """
    return row[idx].strip() if idx is not None and idx < len(row) else ""


def main(argv: list[str]) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        CLI entry point: load the reference file, match its rows against
        the supplied keywords, and write the sorted shortlist.

    Inputs:
        argv (list[str]): command-line arguments, excluding the program name.

    Outputs:
        exit_code (int): 0 on success, 2 if the header row, or the name or
            expertise column within it, could not be found, OR if --terms
            names a path that looks like a file reference (a recognized
            suffix) but does not exist - every one a refusal by design
            over a malformed/unexpected input, not a crash (R12; the
            header/column case used to return 1, which R12 reserves for
            an unplanned failure, until 2026-10-15 review finding L5; the
            --terms case used to silently search the literal path string
            as a keyword, a finding from the same round's re-review).
    --------------------------------------------------------------------------
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", required=True)
    parser.add_argument("--terms", required=True,
                        help="comma-separated terms, or a path to a file with one term per line")
    parser.add_argument("--out", required=True)
    parser.add_argument("--min-matches", type=int, default=1)
    parser.add_argument("--dry-run", action="store_true",
                        help="report the match count, write nothing")
    args = parser.parse_args(argv)

    # The suffix check runs BEFORE any filesystem call: `.exists()` on a long
    # inline comma-separated term list (a real "--terms a, b, c, ..." with
    # ~60 keywords) raises OSError ("file name too long") on Windows, and
    # the old `terms_path.exists() and terms_path.suffix in (...)` ordering
    # called .exists() unconditionally, crashing before the inline-list
    # branch was ever reached (2026-10-15 review finding, H3). Suffix
    # compared lowercased so a real "--terms list.TXT" is still read as a
    # file.
    #
    # A suffix match with a CLEAN "does not exist" (no OSError) is a typo,
    # not an inline list, and is refused rather than silently searched as
    # the literal keyword "terms txt" - a mistyped --terms path used to
    # produce zero matches and overwrite a previous shortlist with an
    # empty one, with nothing printed to say why (2026-10-15 review
    # finding, confirmed by running the script: R8, a silent fallback). An
    # OSError (the pathological long-string case H3 guards) is NOT a
    # typo - it means the string could never have been a real path at
    # all - so it still falls through to the inline branch.
    terms_path = Path(args.terms)
    file_exists = None
    if terms_path.suffix.lower() in (".txt", ".md", ".csv"):
        try:
            file_exists = terms_path.exists()
        except OSError:
            file_exists = None
    if file_exists is False:
        print(f"INVALID: --terms looks like a file reference ({terms_path}) but it does not exist")
        return 2
    if file_exists:
        raw_terms = [line.strip(" -\t") for line in
                     terms_path.read_text(encoding="utf-8").splitlines()]
        terms = [t for t in raw_terms if t and not t.startswith("#")]
    else:
        terms = [t.strip() for t in args.terms.split(",") if t.strip()]
    norm_terms = [(t, norm(t)) for t in terms]

    grid = read_grid(Path(args.file))
    try:
        h = find_header(grid)
    except ValueError as exc:
        print(f"INVALID: {exc}")
        return 2
    header = grid[h]
    # Institution/department/availability first: their hints ("etablissement",
    # "departement", "disponibilite") are specific enough to resolve safely on
    # their own, and excluding their columns before resolving name/expertise
    # is what stops a name hint from ever claiming the institution column
    # (2026-10-08, third code-review round).
    ci_inst = col_index(header, INSTITUTION_HINTS)
    ci_dept = col_index(header, DEPARTMENT_HINTS)
    ci_avail = col_index(header, AVAILABILITY_HINTS)
    claimed = frozenset(i for i in (ci_inst, ci_dept, ci_avail) if i is not None)
    ci_name = col_index(header, NAME_HINTS, exclude=claimed)
    ci_exp = col_index(header, EXPERTISE_HINTS,
                        exclude=claimed | ({ci_name} if ci_name is not None else frozenset()))
    lang_cols = language_columns(header)
    if ci_name is None or ci_exp is None:
        print("INVALID: name or expertise column not found in header:", header)
        return 2

    # When the availability COLUMN'S OWN HEADER already names the
    # not-available flag ("Not available this year"), the column itself IS
    # the flag - any non-empty cell under it means unavailable, whatever the
    # cell's own text says ("X", "Yes", "1", ...). Checking the CELL text
    # for a not_available_phrases match (as the generic "Availability"
    # header does below) missed every such row, since a bare "X" contains
    # none of those phrases (2026-10-15 review finding, H2 - confirmed by
    # running the script on exactly this layout).
    avail_header_is_flag = (ci_avail is not None
                             and any(phrase in norm(header[ci_avail])
                                     for phrase in NOT_AVAILABLE_PHRASES))

    matches, total, unavailable = [], 0, 0
    for row in grid[h + 1:]:
        name = get(row, ci_name)
        expertise = get(row, ci_exp)
        if not name or not expertise:
            continue
        total += 1
        exp_norm = norm(expertise)
        # Word-boundary match, not substring: "ai" must not match inside
        # "maintenance", nor "ml" inside "html" (2026-10-09 review finding -
        # a raw `in` check inflated match_count, the sort key, on any term
        # that happens to be a substring of an unrelated word). norm()
        # output is alnum-and-space only, so \b around the whole (possibly
        # multi-word) term works for a phrase exactly as for a single word.
        # An optional trailing "s"/"es" lets "neural network" still match
        # "neural networks" and "robot" match "robots" - the exact-boundary
        # fix above also stopped simple plural recall, and the shortlist is
        # meant to be recall-oriented (2026-10-15 review finding, M1).
        # This is a plural suffix only, not general stemming: a spelling
        # variant such as "optimisation"/"optimization" still needs its own
        # term in --terms, the same declined scope as language_columns()'s
        # English/French-only limitation above.
        hit = [orig for orig, nt in norm_terms
               if nt and re.search(rf"\b{re.escape(nt)}(?:es|s)?\b", exp_norm)]
        if len(hit) < args.min_matches:
            continue
        # Only the "not available" flag is normalized to a fixed label; any
        # other declared text (e.g. "Available for 2 reviews max") is kept
        # VERBATIM rather than flattened to a bare "Available" - the SKILL.md
        # workflow (6c) and this script's own docstring promise the file's
        # declared data is surfaced, not summarized (2026-10-08 code review).
        availability = get(row, ci_avail)
        if avail_header_is_flag:
            is_unavailable = bool(availability)
        else:
            is_unavailable = any(phrase in norm(availability)
                                 for phrase in NOT_AVAILABLE_PHRASES)
        if is_unavailable:
            availability = "Not available this year"
            unavailable += 1
        langs = sorted({label for idx, label in lang_cols
                        if idx < len(row) and row[idx].strip()})
        matches.append({
            "name": name,
            "institution": get(row, ci_inst),
            "department": get(row, ci_dept),
            "areas_of_expertise": re.sub(r"\s+", " ", expertise),
            "matched_terms": "; ".join(hit),
            "match_count": len(hit),
            "languages_declared": "; ".join(langs),
            "availability": availability,
        })

    matches.sort(key=lambda m: (-m["match_count"], m["name"]))
    out = Path(args.out)
    if args.dry_run:
        print(f"DRY RUN - ROWS SCANNED: {total}  MATCHES: {len(matches)}  "
              f"(of which not-available: {unavailable})  (would write {out})")
    else:
        # atomic_open (tmp + os.replace) and mkdir(parents=True): the old
        # plain open("w") left a crash mid-write able to truncate a
        # previous shortlist, and never created a missing --out directory
        # at all (2026-10-15 review finding, M6 - the same R9 gap
        # table.py/selections.py/exclusions.py already closed, and this
        # script's own output path was the one left behind).
        out.parent.mkdir(parents=True, exist_ok=True)
        with atomic_open(out, newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=OUTPUT_FIELDS)
            writer.writeheader()
            writer.writerows(matches)
        print(f"ROWS SCANNED: {total}  MATCHES: {len(matches)}  "
              f"(of which not-available: {unavailable})  -> {out}")
    for m in matches[:20]:
        flag = " [NOT AVAILABLE]" if m["availability"].startswith("Not") else ""
        print(f"  {m['match_count']}x {m['name']} - {m['institution']}{flag}: {m['matched_terms']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
