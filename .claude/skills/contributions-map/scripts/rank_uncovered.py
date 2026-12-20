# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Pareto Ranking Of The Open Future Works And The Hypothesis Hand-Off.

# RankUncovered — Rank The Remaining Future Works By Pareto Value

One rule serves both methods. ``extract-futureworks`` Step 4 calls the
``rank`` command on its corpus table (no coverage needed), and the map
ranks the OPEN future works (``uncovered`` and ``partially-covered``) with
the same function. The order is:

1. the Pareto front layer: layer 1 holds the future works no other one
   beats on both low effort and high impact, layer 2 the ones beaten only
   by layer 1, and so on (this is the actual Pareto notion; a ratio alone
   ties a trivial item with a heavy one);
2. inside a layer, ``impact / effort`` times a recurrence multiplier
   (a work stated again by another paper weighs more);
3. the ``fw_id``, so two runs on the same input give the same file (R19).

A future work with no rating (effort or impact 0) is listed apart and
never defaulted. A rating out of range is an error naming the future work.
All decision values come from ``map_config.json`` (R0, R4).

This script formulates NO hypothesis, objective or methodology. The hand-off
file ``<basename>_uncovered_futurework.json`` is the versioned entry point
of the hypothesis-design skill (ResearchTools issue #113): the contract is
``references/handoff-contract.md``.

Exit codes of the command line (R12): 0 success, 2 refusal (a missing file or
an input that breaks the contract), nothing written on a refusal.
"""

import argparse
import html
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from map_common import Group_Recurrent_Future_Works, Load_Map_Config, Validate_Basename
from merge_inputs import Load_Future_Works

# ReasonCodes — Why A Ranked Item's Evidence Is Incomplete
REASON_UNCHECKED_PAPERS = "unchecked_papers"
REASON_NO_LATER_PAPER = "no_later_paper_in_corpus"

# ExitCodes (R12) — 0 Success, 2 Refusal By Design
EXIT_OK = 0
EXIT_REFUSED = 2


@dataclass
class RankedFutureWork:
    """One Ranked Open Future Work (One Recurrence Group Representative)."""

    fw_id: str
    pareto_score: float
    recurrence: int
    effort: int
    impact: int
    citekey: str = ""
    statement: str = ""
    category: str = ""
    front_layer: int = 0
    status: str = ""
    covering_citekey: str = ""
    reason: str = ""
    confidence: str = ""
    confidence_reasons: list = field(default_factory=list)


def _Validate_Rating(future_work, config):
    """Refuse A Rating Outside 0 (Not Rated) Or The Configured Range."""
    for name, value in (("effort", future_work.effort), ("impact", future_work.impact)):
        if value != 0 and not config["rating_min"] <= value <= config["rating_max"]:
            raise ValueError(
                "Future work %s: %s %r is outside %d to %d (0 means not rated)"
                % (future_work.fw_id, name, value, config["rating_min"], config["rating_max"])
            )


def _Score(future_work, recurrence, config):
    """Return impact / effort Times The Recurrence Multiplier."""
    multiplier = 1 + config["recurrence_bonus_per_repeat"] * (recurrence - 1)
    return future_work.impact / future_work.effort * multiplier


def _Dominates(first_point, second_point):
    """True When first_point has no more effort, no less impact, and one strictly better."""
    return (
        first_point[0] <= second_point[0]
        and first_point[1] >= second_point[1]
        and first_point != second_point
    )


def _Assign_Front_Layers(items):
    """Set ``front_layer`` On Each Item By Non-Dominated Sorting On (Effort, Impact).

    Works on the distinct (effort, impact) points only: ratings are small
    integers, so the point set is tiny whatever the number of items.
    """
    remaining = {(item.effort, item.impact) for item in items}
    layer_of_point = {}
    layer = 1
    while remaining:
        front = {
            point
            for point in remaining
            if not any(_Dominates(other, point) for other in remaining)
        }
        for point in front:
            layer_of_point[point] = layer
        remaining -= front
        layer += 1
    for item in items:
        item.front_layer = layer_of_point[(item.effort, item.impact)]


def _Sort_Ranked(items):
    """Order By Front Layer, Then Score (High First), Then fw_id."""
    items.sort(key=lambda item: (item.front_layer, -item.pareto_score, item.fw_id))


def Rank_Future_Works(future_works, config=None):
    """Rank Rated Future Works By The One Shared Rule, Coverage Not Needed.

    Inputs: future_works (list of FutureWork), config (optional dict from
    ``Load_Map_Config``).
    Outputs: (ranked, unrated). ``ranked`` holds one RankedFutureWork per
    recurrence group, ordered; ``unrated`` the group representatives whose
    effort or impact is 0, in input order.
    Raises: ValueError naming the future work on a rating out of range.
    """
    config = config or Load_Map_Config()
    for future_work in future_works:
        _Validate_Rating(future_work, config)
    ranked, unrated = [], []
    for representative, recurrence in Group_Recurrent_Future_Works(future_works, config):
        item = _Build_Item(representative, recurrence, config)
        (ranked if item.pareto_score > 0 else unrated).append(item)
    _Assign_Front_Layers(ranked)
    _Sort_Ranked(ranked)
    return ranked, unrated


def _Build_Item(future_work, recurrence, config):
    """Build A RankedFutureWork; Score 0 Marks An Unrated One (No Defaulting)."""
    rated = future_work.effort > 0 and future_work.impact > 0
    return RankedFutureWork(
        fw_id=future_work.fw_id,
        pareto_score=_Score(future_work, recurrence, config) if rated else 0.0,
        recurrence=recurrence,
        effort=future_work.effort,
        impact=future_work.impact,
        citekey=future_work.citekey,
        statement=future_work.statement,
        category=future_work.category,
    )


def Rank_Uncovered(corpus, coverage, basename=None, out_dir=None, config=None):
    """Rank The Open Future Works; Optionally Write The Hand-Off Files.

    Purpose: the open set is every future work whose FINAL status is in
    ``ranked_statuses`` (uncovered and partially-covered). ``unjudgeable``
    and unrated items are listed apart and never ranked.
    Inputs: corpus (Corpus), coverage (rows with final statuses, see
    ``coverage.Apply_Judgements``), basename and out_dir (both given to
    write the files), config (optional dict).
    Outputs: list of RankedFutureWork, ordered. With basename and out_dir,
    ``<basename>_uncovered_futurework.json`` and ``.md`` are written.
    Raises: ValueError naming the future work on a rating out of range.
    """
    config = config or Load_Map_Config()
    for future_work in corpus.future_works:
        _Validate_Rating(future_work, config)
    row_by_id = {row.fw_id: row for row in coverage}
    ranked, unrated, unjudgeable = [], [], []
    for representative, recurrence in Group_Recurrent_Future_Works(corpus.future_works, config):
        row = row_by_id.get(representative.fw_id)
        if row is None:
            continue
        item = _Build_Item(representative, recurrence, config)
        item.status = row.status
        item.covering_citekey = row.contribution_citekey
        item.reason = row.reason
        item.confidence_reasons = _Confidence_Reasons(row)
        item.confidence = "low" if item.confidence_reasons else "normal"
        if row.status == "unjudgeable":
            unjudgeable.append(item)
        elif row.status in config["ranked_statuses"]:
            (ranked if item.pareto_score > 0 else unrated).append(item)
    _Assign_Front_Layers(ranked)
    _Sort_Ranked(ranked)
    if basename and out_dir:
        _Write_Handoff_Files(ranked, unrated, unjudgeable, coverage, basename, out_dir, config)
    return ranked


def _Confidence_Reasons(row):
    """List Why The Evidence Behind An Open Status Is Incomplete."""
    if row.unchecked_citekeys:
        return [REASON_UNCHECKED_PAPERS]
    if row.checked_count == 0:
        return [REASON_NO_LATER_PAPER]
    return []


def _Handoff_Row(item, partial_candidates, unchecked_citekeys):
    """One Hand-Off Row: The Item Plus The Evidence The Hypothesis Skill May Cite."""
    return {
        **asdict(item),
        "partial_candidates": partial_candidates,
        "unchecked_citekeys": unchecked_citekeys,
    }


def _Write_Handoff_Files(ranked, unrated, unjudgeable, coverage, basename, out_dir, config):
    """Write The Versioned Hand-Off As JSON And Markdown."""
    Validate_Basename(basename)
    output_directory = Path(out_dir)
    output_directory.mkdir(parents=True, exist_ok=True)
    near_misses = {
        row.fw_id: [candidate["citekey"] for candidate in row.considered_candidates]
        for row in coverage
    }
    unchecked = {row.fw_id: list(row.unchecked_citekeys) for row in coverage}

    def rows_of(items):
        return [
            _Handoff_Row(item, near_misses.get(item.fw_id, []), unchecked.get(item.fw_id, []))
            for item in items
        ]

    status_counts = {}
    for row in coverage:
        status_counts[row.status] = status_counts.get(row.status, 0) + 1
    uncovered = status_counts.get("uncovered", 0)
    partially_covered = status_counts.get("partially-covered", 0)
    handoff = {
        "schema_version": config["handoff_schema_version"],
        "basename": basename,
        "counts": {
            "uncovered": uncovered,
            "partially_covered": partially_covered,
            "remaining": uncovered + partially_covered,
            "ranked_groups": len(ranked),
            "unrated": len(unrated),
            "unjudgeable": status_counts.get("unjudgeable", 0),
        },
        "ranked": rows_of(ranked),
        "unrated": rows_of(unrated),
        "unjudgeable": rows_of(unjudgeable),
    }
    (output_directory / ("%s_uncovered_futurework.json" % basename)).write_text(
        json.dumps(handoff, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (output_directory / ("%s_uncovered_futurework.md" % basename)).write_text(
        _Build_Handoff_Markdown(handoff), encoding="utf-8"
    )


def _Build_Handoff_Markdown(handoff):
    """Render The Hand-Off As Markdown; Verbatim Values Are Escaped."""
    counts = handoff["counts"]
    lines = [
        "# Open Future Works (Ranked)",
        "",
        "Input to the hypothesis-design agent (ResearchTools issue #113), "
        "schema version %d. No hypothesis, objective or methodology is "
        "formulated here. Absence from the corpus is not proof of worldwide novelty."
        % handoff["schema_version"],
        "",
        "Remaining %d = uncovered %d + partially-covered %d (counted on future-work rows); "
        "%d recurrence groups ranked, %d unrated, %d unjudgeable."
        % (counts["remaining"], counts["uncovered"], counts["partially_covered"],
           counts["ranked_groups"], counts["unrated"], counts["unjudgeable"]),
        "",
        "| Rank | Future work | Paper | Status | Front | Pareto score | Effort | Impact | Recurrence | Confidence | Statement |",
        "| ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |",
    ]
    for rank, row in enumerate(handoff["ranked"], start=1):
        lines.append(
            "| %d | %s | %s | %s | %d | %.2f | %d | %d | %d | %s | %s |"
            % (rank, _Escape_Markdown_Cell(row["fw_id"]), _Escape_Markdown_Cell(row["citekey"]),
               _Escape_Markdown_Cell(row["status"]), row["front_layer"], row["pareto_score"],
               row["effort"], row["impact"], row["recurrence"],
               _Escape_Markdown_Cell(row["confidence"]), _Escape_Markdown_Cell(row["statement"]))
        )
    for title, key in (
        ("Unrated (Listed Apart, Never Ranked)", "unrated"),
        ("Unjudgeable (Listed Apart, Never Ranked)", "unjudgeable"),
    ):
        lines += ["", "## %s" % title, ""]
        for row in handoff[key]:
            lines.append(
                "- %s (%s, %s): %s"
                % (_Escape_Markdown_Cell(row["fw_id"]), _Escape_Markdown_Cell(row["citekey"]),
                   _Escape_Markdown_Cell(row["status"]), _Escape_Markdown_Cell(row["statement"]))
            )
    return "\n".join(lines) + "\n"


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


def Main(argv):
    """Command Line: ``rank --fw <corpus_futurework.json> --out <file> [--bib <file>]``.

    Purpose: give extract-futureworks Step 4 the same rule as the map.
    Inputs: argv (list of str).
    Outputs: exit code, 0 on success and 2 on a refusal (message on stderr,
    nothing written). The output file holds ``schema_version``, ``ranked``
    and ``unrated``.
    """
    parser = argparse.ArgumentParser(description="Rank the future works of a corpus_futurework.json.")
    subcommands = parser.add_subparsers(dest="command", required=True)
    rank_parser = subcommands.add_parser("rank")
    rank_parser.add_argument("--fw", required=True, help="corpus_futurework.json")
    rank_parser.add_argument("--out", required=True, help="ranking JSON to write")
    rank_parser.add_argument("--bib", default=None, help="optional .bib, year fallback")
    arguments = parser.parse_args(argv)
    config = Load_Map_Config()
    try:
        future_works = Load_Future_Works(arguments.fw, arguments.bib)
        ranked, unrated = Rank_Future_Works(future_works, config)
    except (OSError, ValueError) as error:
        print("rank refused: %s" % error, file=sys.stderr)
        return EXIT_REFUSED
    payload = {
        "schema_version": config["handoff_schema_version"],
        "ranked": [asdict(item) for item in ranked],
        "unrated": [asdict(item) for item in unrated],
    }
    Path(arguments.out).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(Main(sys.argv[1:]))
