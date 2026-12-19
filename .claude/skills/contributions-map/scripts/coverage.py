# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Date-Aware Coverage Matching Between Future Works And Contributions.

# MatchCoverage — Propose Candidate Coverage Pairs By Year And Overlap

A future work stated by a paper of year Y is covered only by a
contribution from a paper of year strictly greater than Y; a same-year
contribution is at best a partial candidate. This script only PROPOSES
candidates: the calling agent judges the semantic match and decides
``covered`` / ``partially-covered`` / ``uncovered`` / ``unjudgeable``.
Without a verbatim source sentence on both sides, a future work stays
``unjudgeable`` — it is never marked covered by default.

A paper never covers its own future work: the source paper is excluded
from the candidates. A future work whose statement carries no content
words is ``unjudgeable``, not ``uncovered``. When later or same-year
papers exist whose full text is missing, they are listed explicitly in
``unchecked_citekeys`` — never silently counted as having no
contribution — and the future work is ``unjudgeable`` only when no
readable later-or-same-year paper could be checked at all. A paper with
status ``no-contribution`` was retrieved and read, so it counts as
checked: it simply scores 0.0.
"""

from dataclasses import dataclass, field

from map_common import Group_Recurrent_Future_Works, Normalize_Text

# CoverageOverlapThreshold — Minimum Jaccard Overlap For A Candidate Pair
COVERAGE_OVERLAP_THRESHOLD = 0.34


@dataclass
class Coverage:
    """One Proposed Coverage Pair, With Its Candidate Status."""

    fw_id: str
    contribution_citekey: str
    score: float
    status: str
    unchecked_citekeys: list = field(default_factory=list)
    considered_candidates: list = field(default_factory=list)


def Match_Coverage(corpus):
    """Propose Candidate Coverage For Every Future Work In The Corpus.

    One row per future work, in corpus order. Recurrent future works
    share the status of their group's representative, so every row of a
    group agrees with the coverage table and the renders.
    """
    grouped_future_works = Group_Recurrent_Future_Works(corpus.future_works)
    sentence_token_sets = {
        paper.citekey: _Sentence_Token_Sets(paper)
        for paper in corpus.papers.values()
    }
    group_statuses = {}
    for representative, _recurrence in grouped_future_works:
        group_statuses[id(representative)] = _Match_One_Future_Work(
            corpus, representative, sentence_token_sets
        )
    representative_by_future_work = _Build_Representative_Map(
        corpus.future_works, grouped_future_works
    )
    coverage_rows = []
    for future_work in corpus.future_works:
        representative = representative_by_future_work.get(
            id(future_work), future_work
        )
        group_row = group_statuses[id(representative)]
        if group_row.contribution_citekey:
            # GroupSharedStatus — The Representative's Covering Paper May
            # Be Invalid For This Member (Own Paper, Or Not Later)
            covering_paper = corpus.papers.get(group_row.contribution_citekey)
            if (
                covering_paper is None
                or covering_paper.year <= future_work.year
                or covering_paper.citekey == future_work.citekey
            ):
                group_row = _Match_One_Future_Work(
                    corpus, future_work, sentence_token_sets
                )
        coverage_rows.append(
            Coverage(
                fw_id=future_work.fw_id,
                contribution_citekey=group_row.contribution_citekey,
                score=group_row.score,
                status=group_row.status,
                unchecked_citekeys=list(group_row.unchecked_citekeys),
                considered_candidates=list(group_row.considered_candidates),
            )
        )
    return coverage_rows


def _Build_Representative_Map(future_works, grouped_future_works):
    """Map Every Future Work To Its Recurrence Group Representative.

    Token sets are computed once per future work and once per
    representative, so the lookup is one pass instead of a fresh
    tokenisation per comparison.
    """
    from map_common import GROUPING_OVERLAP_THRESHOLD, Group_Tokens, Tokens_Match

    tokens_by_future_work = {
        id(future_work): Group_Tokens(future_work) for future_work in future_works
    }
    representative_tokens = [
        Group_Tokens(representative)
        for representative, _recurrence in grouped_future_works
    ]
    representative_by_future_work = {}
    for future_work in future_works:
        future_work_tokens = tokens_by_future_work[id(future_work)]
        for group_index, (representative, _recurrence) in enumerate(
            grouped_future_works
        ):
            if future_work is representative:
                representative_by_future_work[id(future_work)] = representative
                break
            if Tokens_Match(future_work_tokens, representative_tokens[group_index]):
                representative_by_future_work[id(future_work)] = representative
                break
        else:
            representative_by_future_work[id(future_work)] = future_work
    return representative_by_future_work


def Build_Coverage_Table(corpus):
    """Count Coverage Statuses Across The Corpus Future Works."""
    coverage_rows = Match_Coverage(corpus)
    status_counts = {}
    for coverage_row in coverage_rows:
        status_counts[coverage_row.status] = status_counts.get(coverage_row.status, 0) + 1
    status_counts["total"] = len(coverage_rows)
    return status_counts


def _Match_One_Future_Work(corpus, future_work, sentence_token_sets):
    """Match One Future Work Against Later Contributions In The Corpus."""
    if not Normalize_Text(future_work.statement):
        return Coverage(
            fw_id=future_work.fw_id,
            contribution_citekey="",
            score=0.0,
            status="unjudgeable",
        )
    source_paper = corpus.papers.get(future_work.citekey)
    if source_paper is None or source_paper.contribution_status in ("unreadable", "empty"):
        return Coverage(
            fw_id=future_work.fw_id,
            contribution_citekey="",
            score=0.0,
            status="unjudgeable",
        )
    later_candidates = []
    same_year_candidates = []
    unchecked_citekeys = []
    considered_candidates = []
    for candidate_paper in corpus.papers.values():
        if candidate_paper.citekey == future_work.citekey:
            continue
        if candidate_paper.year < future_work.year:
            continue
        if candidate_paper.contribution_status in ("unreadable", "empty"):
            unchecked_citekeys.append(candidate_paper.citekey)
            continue
        candidate_score = _Best_Sentence_Score(
            future_work.statement, sentence_token_sets.get(candidate_paper.citekey, [])
        )
        if candidate_score > 0.0:
            considered_candidates.append(
                {"citekey": candidate_paper.citekey, "score": candidate_score}
            )
        if candidate_paper.year > future_work.year:
            later_candidates.append((candidate_score, candidate_paper.citekey))
        else:
            same_year_candidates.append((candidate_score, candidate_paper.citekey))
    considered_candidates.sort(key=lambda candidate: (-candidate["score"], candidate["citekey"]))
    best_later = max(later_candidates, default=(0.0, ""))
    best_same_year = max(same_year_candidates, default=(0.0, ""))
    if best_later[0] >= COVERAGE_OVERLAP_THRESHOLD:
        return Coverage(
            fw_id=future_work.fw_id,
            contribution_citekey=best_later[1],
            score=best_later[0],
            status="candidate-covered",
            unchecked_citekeys=sorted(unchecked_citekeys),
            considered_candidates=considered_candidates,
        )
    if best_same_year[0] >= COVERAGE_OVERLAP_THRESHOLD:
        return Coverage(
            fw_id=future_work.fw_id,
            contribution_citekey=best_same_year[1],
            score=best_same_year[0],
            status="candidate-partial",
            unchecked_citekeys=sorted(unchecked_citekeys),
            considered_candidates=considered_candidates,
        )
    if unchecked_citekeys and not later_candidates and not same_year_candidates:
        return Coverage(
            fw_id=future_work.fw_id,
            contribution_citekey="",
            score=0.0,
            status="unjudgeable",
            unchecked_citekeys=sorted(unchecked_citekeys),
            considered_candidates=considered_candidates,
        )
    return Coverage(
        fw_id=future_work.fw_id,
        contribution_citekey="",
        score=max(best_later[0], best_same_year[0]),
        status="uncovered",
        unchecked_citekeys=sorted(unchecked_citekeys),
        considered_candidates=considered_candidates,
    )


def _Sentence_Token_Sets(candidate_paper):
    """Normalise Each Contribution Sentence Once, Cached Per Paper."""
    token_sets = []
    for sentence in candidate_paper.sentences:
        if not isinstance(sentence, dict):
            continue
        token_sets.append(set(Normalize_Text(sentence.get("text", "")).split()))
    return token_sets


def _Best_Sentence_Score(statement, sentence_token_sets):
    """Score The Best Matching Contribution Sentence By Token Overlap."""
    statement_tokens = set(Normalize_Text(statement).split())
    best_score = 0.0
    for sentence_tokens in sentence_token_sets:
        if not statement_tokens or not sentence_tokens:
            continue
        shared_tokens = statement_tokens & sentence_tokens
        union_tokens = statement_tokens | sentence_tokens
        sentence_score = len(shared_tokens) / len(union_tokens)
        if sentence_score > best_score:
            best_score = sentence_score
    return best_score
