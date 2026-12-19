# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Pareto Ranking Of Uncovered Future Works And The Hypothesis Handoff.

# RankUncovered — Rank Uncovered Future Works By Pareto Value

The Pareto value is the existing ``extract-futureworks`` protocol rule
(``impact / effort``, Step 4 of ``futureworks-protocol.md``), reused here
— this task only applies it to the uncovered subset. Recurrence across
several papers raises the score: a future work stated twice is a stronger
opportunity than one stated once.

This script formulates NO hypothesis, objective or methodology. When an
output directory is given, it also writes the handoff files
``<basename>_uncovered_futurework.json`` and ``.md`` — the ranked
uncovered future works with their evidence — explicitly labelled as the
input of the hypothesis-design agent (ResearchTools issue #113).
"""

import html
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from map_common import Group_Recurrent_Future_Works, Validate_Basename

# RecurrenceBonusPerRepeat — Extra Pareto Weight Per Additional Occurrence
RECURRENCE_BONUS_PER_REPEAT = 0.25


@dataclass
class RankedFutureWork:
    """One Ranked Uncovered Future Work, With Its Pareto Score."""

    fw_id: str
    pareto_score: float
    recurrence: int
    effort: int
    impact: int
    citekey: str = ""
    statement: str = ""
    category: str = ""


def Rank_Uncovered(corpus, coverage, basename=None, out_dir=None):
    """Rank The Uncovered Future Works; Optionally Write The Handoff Files."""
    status_by_future_work = {
        coverage_row.fw_id: coverage_row.status for coverage_row in coverage
    }
    grouped_future_works = Group_Recurrent_Future_Works(corpus.future_works)
    ranked_future_works = []
    for future_work, recurrence in grouped_future_works:
        if status_by_future_work.get(future_work.fw_id) != "uncovered":
            continue
        if future_work.effort < 0 or future_work.impact < 0:
            raise ValueError(
                "Future work %s has a negative effort or impact"
                % future_work.fw_id
            )
        safe_effort = future_work.effort if future_work.effort else 1
        base_score = future_work.impact / safe_effort
        recurrence_multiplier = 1 + RECURRENCE_BONUS_PER_REPEAT * (recurrence - 1)
        ranked_future_works.append(
            RankedFutureWork(
                fw_id=future_work.fw_id,
                pareto_score=base_score * recurrence_multiplier,
                recurrence=recurrence,
                effort=future_work.effort,
                impact=future_work.impact,
                citekey=future_work.citekey,
                statement=future_work.statement,
                category=future_work.category,
            )
        )
    ranked_future_works.sort(key=lambda ranked: (-ranked.pareto_score, ranked.fw_id))
    if basename and out_dir:
        _Write_Handoff_Files(ranked_future_works, corpus, coverage, basename, out_dir)
    return ranked_future_works


def _Write_Handoff_Files(ranked_future_works, corpus, coverage, basename, out_dir):
    """Write The Ranked Uncovered Future Works As JSON And Markdown."""
    Validate_Basename(basename)
    output_directory = Path(out_dir)
    output_directory.mkdir(parents=True, exist_ok=True)
    partial_candidates = {}
    for coverage_row in coverage:
        partial_candidates[coverage_row.fw_id] = [
            candidate["citekey"] for candidate in coverage_row.considered_candidates
        ]
    handoff_rows = []
    for ranked in ranked_future_works:
        handoff_rows.append(
            {
                **asdict(ranked),
                "partial_candidates": partial_candidates.get(ranked.fw_id, []),
            }
        )
    json_name = "%s_uncovered_futurework.json" % basename
    (output_directory / json_name).write_text(
        json.dumps(handoff_rows, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    unjudgeable_works = [
        future_work
        for future_work in corpus.future_works
        if _Coverage_Status(coverage, future_work.fw_id) == "unjudgeable"
    ]
    markdown_lines = [
        "# Uncovered Future Works (Ranked)",
        "",
        "Input to the hypothesis-design agent (ResearchTools issue #113). "
        "No hypothesis, objective or methodology is formulated here.",
        "",
        "| Future work | Paper | Statement | Effort | Impact | Recurrence | Pareto score |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for ranked in ranked_future_works:
        markdown_lines.append(
            "| %s | %s | %s | %d | %d | %d | %.2f |"
            % (
                _Escape_Markdown_Cell(ranked.fw_id),
                _Escape_Markdown_Cell(ranked.citekey),
                _Escape_Markdown_Cell(ranked.statement),
                ranked.effort,
                ranked.impact,
                ranked.recurrence,
                ranked.pareto_score,
            )
        )
    markdown_lines += [
        "",
        "## Unjudgeable (Listed Separately, Never Ranked)",
        "",
    ]
    for future_work in unjudgeable_works:
        markdown_lines.append(
            "- %s (%s): %s"
            % (
                _Escape_Markdown_Cell(future_work.fw_id),
                _Escape_Markdown_Cell(future_work.citekey),
                _Escape_Markdown_Cell(future_work.statement),
            )
        )
    markdown_name = "%s_uncovered_futurework.md" % basename
    (output_directory / markdown_name).write_text(
        "\n".join(markdown_lines) + "\n", encoding="utf-8"
    )


def _Escape_Markdown_Cell(text):
    """Escape A Verbatim Value For A Markdown Table Cell Or List Item.

    Pipes would break the table, newlines would break the row, and raw
    HTML would execute when the file is rendered — all three are neutralised.
    Backslashes are escaped first so a verbatim ``\\|`` cannot smuggle a
    live cell separator through, and brackets are escaped so a verbatim
    ``[text](javascript:...)`` cannot become a clickable link.
    """
    cleaned_text = str(text).replace("\r", " ").replace("\n", " ")
    escaped_text = html.escape(cleaned_text)
    return (
        escaped_text.replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )


def _Coverage_Status(coverage, fw_id):
    """Return The Coverage Status Recorded For One Future Work."""
    for coverage_row in coverage:
        if coverage_row.fw_id == fw_id:
            return coverage_row.status
    return ""
