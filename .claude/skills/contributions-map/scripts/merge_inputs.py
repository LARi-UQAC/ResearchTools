# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Merge The Future-Works And Contributions Extractions Into One Corpus.

# LoadCorpus — Merge FutureWorks And Contributions Into One Corpus

Inputs are the outputs of the existing ResearchTools extract skills:
``<basename>_corpus_futurework.json`` and ``contributions.json``. This
module never re-extracts anything and never invents a paper year: a year
missing from both the JSON input and the optional ``.bib`` file raises a
``ValueError`` naming the file and the citation key.
"""

import re
from pathlib import Path

from map_common import (
    MAX_CORPUS_NODES,
    Contribution,
    Corpus,
    FutureWork,
    Load_Bib_Years,
    Load_Json_File,
    Load_Map_Config,
    Paper,
)


def Load_Corpus(future_works_path, contributions_path, bib_path=None):
    """Load FutureWorks And Contributions And Merge Them Into A Corpus."""
    future_works_data = Load_Json_File(future_works_path)
    contributions_data = Load_Json_File(contributions_path)
    _Validate_Top_Level(future_works_data, "future_works", future_works_path)
    _Validate_Top_Level(contributions_data, "papers", contributions_path)
    bib_years = Load_Bib_Years(bib_path) if bib_path else {}

    papers = {}
    contributions = {}
    for paper_row in contributions_data.get("papers", []):
        _Validate_Row(paper_row, contributions_path)
        citekey = _Read_Text(paper_row, "citekey")
        if citekey in papers:
            raise ValueError(
                "%s: duplicate paper %s (each citekey must appear once)"
                % (Path(contributions_path).name, citekey or "<unknown>")
            )
        paper_year = _Resolve_Year(paper_row, citekey, contributions_path, bib_years)
        paper_status = paper_row.get("status", "unreadable")
        sentences = paper_row.get("sentences", [])
        if not isinstance(sentences, list):
            raise ValueError(
                "%s: paper %s has a non-list 'sentences' field"
                % (Path(contributions_path).name, citekey or "<unknown>")
            )
        sentences = [
            _Validate_Sentence(sentence, citekey, contributions_path)
            for sentence in sentences
        ]
        papers[citekey] = Paper(
            citekey=citekey,
            year=paper_year,
            contribution_status=paper_status,
            sentences=list(sentences),
            title=_Read_Text(paper_row, "title"),
        )
        contributions[citekey] = Contribution(
            citekey=citekey,
            year=paper_year,
            status=paper_status,
            sentences=list(sentences),
        )

    future_works = []
    seen_future_work_ids = set()
    for future_work_row in future_works_data.get("future_works", []):
        _Validate_Row(future_work_row, future_works_path)
        fw_id = _Read_Text(future_work_row, "fw_id")
        if fw_id in seen_future_work_ids:
            raise ValueError(
                "%s: duplicate future work %s (each fw_id must appear once)"
                % (Path(future_works_path).name, fw_id or "<unknown>")
            )
        seen_future_work_ids.add(fw_id)
        citekey = _Read_Text(future_work_row, "citekey")
        future_work_year = _Resolve_Year(
            future_work_row, citekey, future_works_path, bib_years
        )
        if citekey and citekey not in papers:
            # A future-work source with no contributions entry was never
            # retrieved: its contribution status stays unreadable, it is
            # never silently counted as having no contribution.
            papers[citekey] = Paper(
                citekey=citekey,
                year=future_work_year,
                contribution_status="unreadable",
            )
            contributions[citekey] = Contribution(
                citekey=citekey,
                year=future_work_year,
                status="unreadable",
                sentences=[],
            )
        future_works.append(
            FutureWork(
                fw_id=fw_id,
                citekey=citekey,
                year=future_work_year,
                statement=_Read_Text(future_work_row, "statement"),
                category=_Read_Text(future_work_row, "category"),
                effort=_Read_Number(
                    future_work_row, "effort", future_works_path
                ),
                impact=_Read_Number(
                    future_work_row, "impact", future_works_path
                ),
            )
        )

    _Validate_Node_Identifiers(papers, future_works)
    if len(papers) + len(future_works) > MAX_CORPUS_NODES:
        raise ValueError(
            "Corpus has %d nodes, over the %d node limit"
            % (len(papers) + len(future_works), MAX_CORPUS_NODES)
        )
    return Corpus(papers=papers, future_works=future_works, contributions=contributions)


def Load_Future_Works(future_works_path, bib_path=None):
    """Load Only The Future-Work Rows Of A corpus_futurework.json.

    Purpose: rank the rows of ``extract-futureworks`` (Step 4) before any
    contribution data exists, with the same row validation as Load_Corpus.
    Inputs: future_works_path (path), bib_path (optional, year fallback).
    Outputs: list of FutureWork in file order.
    Raises: ValueError naming file and field on a bad row or a duplicate
    fw_id; FileNotFoundError when the file is missing.
    """
    future_works_data = Load_Json_File(future_works_path)
    _Validate_Top_Level(future_works_data, "future_works", future_works_path)
    bib_years = Load_Bib_Years(bib_path) if bib_path else {}
    future_works = []
    seen_future_work_ids = set()
    for future_work_row in future_works_data.get("future_works", []):
        _Validate_Row(future_work_row, future_works_path)
        fw_id = _Read_Text(future_work_row, "fw_id")
        if fw_id in seen_future_work_ids:
            raise ValueError(
                "%s: duplicate future work %s (each fw_id must appear once)"
                % (Path(future_works_path).name, fw_id or "<unknown>")
            )
        seen_future_work_ids.add(fw_id)
        citekey = _Read_Text(future_work_row, "citekey")
        future_works.append(
            FutureWork(
                fw_id=fw_id,
                citekey=citekey,
                year=_Resolve_Year(future_work_row, citekey, future_works_path, bib_years),
                statement=_Read_Text(future_work_row, "statement"),
                category=_Read_Text(future_work_row, "category"),
                effort=_Read_Number(future_work_row, "effort", future_works_path),
                impact=_Read_Number(future_work_row, "impact", future_works_path),
            )
        )
    return future_works


def _Validate_Sentence(sentence, citekey, file_path):
    """Check One Contribution Sentence Row And Normalise Its Text Fields."""
    if not isinstance(sentence, dict):
        raise ValueError(
            "%s: paper %s has a sentence row that is not an object"
            % (Path(file_path).name, citekey or "<unknown>")
        )
    validated_sentence = dict(sentence)
    for text_field in ("text", "kind"):
        raw_value = validated_sentence.get(text_field, "")
        if raw_value is None:
            validated_sentence[text_field] = ""
        elif not isinstance(raw_value, str):
            raise ValueError(
                "%s: paper %s has a non-string sentence '%s'"
                % (Path(file_path).name, citekey or "<unknown>", text_field)
            )
    position = validated_sentence.get("position", "")
    if position is not None and not isinstance(position, (str, int)):
        raise ValueError(
            "%s: paper %s has a non-string, non-integer sentence 'position'"
            % (Path(file_path).name, citekey or "<unknown>")
        )
    return validated_sentence


def _Validate_Node_Identifiers(papers, future_works):
    """Reject Identifier Collisions That Would Merge Two Map Nodes."""
    future_work_ids = {future_work.fw_id for future_work in future_works}
    paper_citekeys = set(papers)
    collisions = future_work_ids & paper_citekeys
    axis_shaped_ids = {
        identifier
        for identifier in future_work_ids | paper_citekeys
        if re.fullmatch(r"axis_\d+", identifier or "")
    }
    generated_prefix_ids = {
        identifier
        for identifier in future_work_ids | paper_citekeys
        if re.match(r"^(concept|contribution)_", identifier or "")
    }
    if collisions:
        raise ValueError(
            "Identifier collision: %s is both a future-work id and a citekey"
            % sorted(collisions)[0]
        )
    if axis_shaped_ids:
        raise ValueError(
            "Identifier collision: %s looks like a generated axis id"
            % sorted(axis_shaped_ids)[0]
        )
    if generated_prefix_ids:
        raise ValueError(
            "Identifier collision: %s looks like a generated concept or contribution id"
            % sorted(generated_prefix_ids)[0]
        )


def _Read_Text(row, field_name):
    """Read A Text Field, Treating JSON Null As An Empty String."""
    raw_value = row.get(field_name, "")
    if raw_value is None:
        return ""
    return str(raw_value)


def _Validate_Top_Level(data, expected_key, file_path):
    """Check The Top-Level Shape Of A Loaded JSON Input."""
    if not isinstance(data, dict) or not isinstance(data.get(expected_key), list):
        raise ValueError(
            "%s: expected an object with a '%s' list"
            % (Path(file_path).name, expected_key)
        )


def _Validate_Row(row, file_path):
    """Check That One Input Row Is An Object."""
    if not isinstance(row, dict):
        raise ValueError(
            "%s: expected each row to be an object, got %s"
            % (Path(file_path).name, type(row).__name__)
        )


def _Read_Number(row, field_name, file_path):
    """Read A Numeric Field, Naming The File And Field On Bad Input.

    Non-integral numbers are rejected rather than silently truncated.
    Effort and impact follow the extract-futureworks protocol range
    (``rating_max`` of the configuration, with 0 meaning "not rated": the
    ranking lists such a future work apart and never defaults it).
    """
    raw_value = row.get(field_name, 0) or 0
    if isinstance(raw_value, bool):
        raise ValueError(
            "%s: field '%s' must be a number, got %r"
            % (Path(file_path).name, field_name, raw_value)
        )
    if isinstance(raw_value, float) and not raw_value.is_integer():
        raise ValueError(
            "%s: field '%s' must be an integer, got %r"
            % (Path(file_path).name, field_name, raw_value)
        )
    try:
        number = int(raw_value)
    except (TypeError, ValueError):
        raise ValueError(
            "%s: field '%s' must be a number, got %r"
            % (Path(file_path).name, field_name, raw_value)
        ) from None
    rating_max = Load_Map_Config()["rating_max"]
    if field_name in ("effort", "impact") and not 0 <= number <= rating_max:
        raise ValueError(
            "%s: field '%s' must be between 0 and %d, got %r"
            % (Path(file_path).name, field_name, rating_max, raw_value)
        )
    return number


def _Resolve_Year(row, citekey, file_path, bib_years):
    """Resolve A Paper Year From The Row, Falling Back To The Bib File."""
    row_year = row.get("year")
    if row_year:
        if isinstance(row_year, bool):
            raise ValueError(
                "%s: paper %s has a boolean year"
                % (Path(file_path).name, citekey or "<unknown>")
            )
        if isinstance(row_year, float) and not row_year.is_integer():
            raise ValueError(
                "%s: paper %s has a non-integral year %r"
                % (Path(file_path).name, citekey or "<unknown>", row_year)
            )
        try:
            return int(row_year)
        except (TypeError, ValueError):
            raise ValueError(
                "%s: paper %s has a non-numeric year %r"
                % (Path(file_path).name, citekey or "<unknown>", row_year)
            ) from None
    if citekey in bib_years:
        return bib_years[citekey]
    raise ValueError(
        "%s: no year for paper %s (missing in the JSON and in the .bib file)"
        % (Path(file_path).name, citekey or "<unknown>")
    )
