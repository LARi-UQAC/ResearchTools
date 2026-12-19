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
``covered`` / ``partially-covered`` / ``uncovered`` / ``unjudgeable``,
and ``Apply_Judgements`` records that decision. Without a verbatim source
sentence on both sides, a future work stays ``unjudgeable`` — it is never
marked covered by default.

A paper never covers its own future work: the source paper is excluded
from the candidates. A future work whose statement carries no content
words is ``unjudgeable``, not ``uncovered``. When later or same-year
papers exist whose full text is missing, they are listed explicitly in
``unchecked_citekeys`` — never silently counted as having no
contribution — and the future work is ``unjudgeable`` only when no
readable later-or-same-year paper could be checked at all. A paper with
status ``no-contribution`` was retrieved and read, so it counts as
checked: it simply scores 0.0.

When the source paper has no readable contributions entry the status
stays ``unjudgeable``, but the candidate evidence is still computed
and kept on the row, so the agent can override with the evidence in
hand instead of reaching into private functions (measured 2026-12-19:
8 of the 11 real-corpus future works needed that override).
"""

from dataclasses import dataclass, field, replace

from map_common import (
    FINAL_STATUSES,
    Group_Recurrent_Future_Works,
    Group_Tokens,
    Load_Map_Config,
    Normalize_Text,
    Tokens_Match,
)

# StatusesThatNameACoveringPaper — The Final Statuses That Need A Covering Citekey
COVERING_STATUSES = ("covered", "partially-covered")


@dataclass
class Coverage:
    """One Proposed Coverage Pair, With Its Candidate Status.

    ``checked_count`` is the number of readable later-or-same-year papers
    compared; ``reason`` is the agent's reason once a judgement is applied.
    """

    fw_id: str
    contribution_citekey: str
    score: float
    status: str
    unchecked_citekeys: list = field(default_factory=list)
    considered_candidates: list = field(default_factory=list)
    reason: str = ""
    checked_count: int = 0


def Match_Coverage(corpus, config=None):
    """Propose Candidate Coverage For Every Future Work In The Corpus.

    One row per future work, in corpus order. Recurrent future works
    share the status of their group's representative, so every row of a
    group agrees with the coverage table and the renders.

    Inputs: corpus (Corpus), config (optional dict from
    ``Load_Map_Config``; the overlap thresholds come from it, never from
    a literal).
    Outputs: list of Coverage rows.
    """
    config = config or Load_Map_Config()
    grouped_future_works = Group_Recurrent_Future_Works(corpus.future_works, config)
    sentence_token_sets = {
        paper.citekey: _Sentence_Token_Sets(paper)
        for paper in corpus.papers.values()
    }
    group_statuses = {}
    for representative, _recurrence in grouped_future_works:
        group_statuses[id(representative)] = _Match_One_Future_Work(
            corpus, representative, sentence_token_sets, config
        )
    representative_by_future_work = _Build_Representative_Map(
        corpus.future_works, grouped_future_works, config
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
                    corpus, future_work, sentence_token_sets, config
                )
        coverage_rows.append(
            Coverage(
                fw_id=future_work.fw_id,
                contribution_citekey=group_row.contribution_citekey,
                score=group_row.score,
                status=group_row.status,
                unchecked_citekeys=list(group_row.unchecked_citekeys),
                considered_candidates=list(group_row.considered_candidates),
                checked_count=group_row.checked_count,
            )
        )
    return coverage_rows


def Apply_Judgements(corpus, coverage, judgements):
    """Record The Agent's Final Statuses On The Coverage Rows.

    Purpose: the scripts only propose; the agent decides. This function is
    the one place where a decision enters the pipeline, so it refuses
    anything unknown or unreasoned instead of guessing (R8).
    Inputs: corpus (Corpus), coverage (rows from ``Match_Coverage``),
    judgements (dict mapping each fw_id to ``{"status", "covering_citekey",
    "reason"}``; the covering citekey is empty unless the status is
    ``covered`` or ``partially-covered``).
    Outputs: a NEW list of Coverage rows in the same order, with the final
    status, the covering paper and the reason; the input rows are untouched.
    Raises: ValueError naming the future work when a judgement is missing
    or unknown, the status is not final, the reason is empty, the covering
    paper is absent from the corpus, is the future work's own paper, is not
    strictly later (covered) or earlier (partially-covered), or a status that
    names no covering paper names one.
    """
    future_works_by_id = {future_work.fw_id: future_work for future_work in corpus.future_works}
    for fw_id in judgements:
        if fw_id not in future_works_by_id:
            raise ValueError("judgement names unknown future work %s" % fw_id)
    final_rows = []
    for row in coverage:
        judgement = judgements.get(row.fw_id)
        if judgement is None:
            raise ValueError("no judgement for future work %s" % row.fw_id)
        status = judgement.get("status")
        if status not in FINAL_STATUSES:
            raise ValueError("future work %s: unknown final status %r" % (row.fw_id, status))
        reason = judgement.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("future work %s: a judgement needs a reason" % row.fw_id)
        covering_citekey = judgement.get("covering_citekey") or ""
        future_work = future_works_by_id[row.fw_id]
        if status in COVERING_STATUSES:
            covering_paper = corpus.papers.get(covering_citekey)
            if covering_paper is None:
                raise ValueError(
                    "future work %s: covering paper %r is not in the corpus" % (row.fw_id, covering_citekey)
                )
            if covering_citekey == future_work.citekey:
                raise ValueError("future work %s: a paper never covers its own future work" % row.fw_id)
            if status == "covered" and covering_paper.year <= future_work.year:
                raise ValueError(
                    "future work %s: covered needs a strictly later paper (%s is %s, the future work is %s)"
                    % (row.fw_id, covering_citekey, covering_paper.year, future_work.year)
                )
            if status == "partially-covered" and covering_paper.year < future_work.year:
                raise ValueError("future work %s: %s predates the future work" % (row.fw_id, covering_citekey))
        elif covering_citekey:
            raise ValueError(
                "future work %s: status %s names no covering paper, got %r"
                % (row.fw_id, status, covering_citekey)
            )
        final_rows.append(
            replace(
                row,
                status=status,
                contribution_citekey=covering_citekey,
                reason=reason.strip(),
            )
        )
    return final_rows


def _Build_Representative_Map(future_works, grouped_future_works, config):
    """Map Every Future Work To Its Recurrence Group Representative.

    Token sets are computed once per future work and once per
    representative, so the lookup is one pass instead of a fresh
    tokenisation per comparison.
    """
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
            if Tokens_Match(future_work_tokens, representative_tokens[group_index], config):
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


def _Match_One_Future_Work(corpus, future_work, sentence_token_sets, config):
    """Match One Future Work Against Later Contributions In The Corpus."""
    threshold = config["coverage_overlap_threshold"]
    if not Normalize_Text(future_work.statement):
        return Coverage(
            fw_id=future_work.fw_id,
            contribution_citekey="",
            score=0.0,
            status="unjudgeable",
        )
    source_paper = corpus.papers.get(future_work.citekey)
    source_unreadable = source_paper is None or source_paper.contribution_status in (
        "unreadable",
        "empty",
    )
    later_candidates = []
    same_year_candidates = []
    unchecked_citekeys = []
    considered_candidates = []
    checked_count = 0
    for candidate_paper in corpus.papers.values():
        if candidate_paper.citekey == future_work.citekey:
            continue
        if candidate_paper.year < future_work.year:
            continue
        if candidate_paper.contribution_status in ("unreadable", "empty"):
            unchecked_citekeys.append(candidate_paper.citekey)
            continue
        checked_count += 1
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
    if source_unreadable:
        # EvidenceBeforeTheGate — Stay Unjudgeable, But Keep What Was Compared
        return Coverage(
            fw_id=future_work.fw_id,
            contribution_citekey="",
            score=0.0,
            status="unjudgeable",
            unchecked_citekeys=sorted(unchecked_citekeys),
            considered_candidates=considered_candidates,
            checked_count=checked_count,
        )
    best_later = max(later_candidates, default=(0.0, ""))
    best_same_year = max(same_year_candidates, default=(0.0, ""))
    if best_later[0] >= threshold:
        return Coverage(
            fw_id=future_work.fw_id,
            contribution_citekey=best_later[1],
            score=best_later[0],
            status="candidate-covered",
            unchecked_citekeys=sorted(unchecked_citekeys),
            considered_candidates=considered_candidates,
            checked_count=checked_count,
        )
    if best_same_year[0] >= threshold:
        return Coverage(
            fw_id=future_work.fw_id,
            contribution_citekey=best_same_year[1],
            score=best_same_year[0],
            status="candidate-partial",
            unchecked_citekeys=sorted(unchecked_citekeys),
            considered_candidates=considered_candidates,
            checked_count=checked_count,
        )
    if unchecked_citekeys and not later_candidates and not same_year_candidates:
        return Coverage(
            fw_id=future_work.fw_id,
            contribution_citekey="",
            score=0.0,
            status="unjudgeable",
            unchecked_citekeys=sorted(unchecked_citekeys),
            considered_candidates=considered_candidates,
            checked_count=checked_count,
        )
    return Coverage(
        fw_id=future_work.fw_id,
        contribution_citekey="",
        score=max(best_later[0], best_same_year[0]),
        status="uncovered",
        unchecked_citekeys=sorted(unchecked_citekeys),
        considered_candidates=considered_candidates,
        checked_count=checked_count,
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
