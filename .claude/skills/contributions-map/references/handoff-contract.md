# Hand-off contract: contributions-map to the hypothesis skill (Issue 113)
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-19
-->

This file is the ENTRY POINT of the `design-hypothesis` skill (ResearchTools Issue 113), which
`scopus-researcher` calls at Step 10 and `litreview-updater` after its Step 5c re-map.
`contributions-map` identifies and ranks the future works that remain open. It formulates no
hypothesis. The hypothesis skill reads the files below and never edits them, and its validator
(`design-hypothesis/scripts/validate_register.py check-handoff`) enforces the rules of this file
on a register.

## Files (all in the review's `out/`)

| File | Written by | Holds |
|---|---|---|
| `<basename>_uncovered_futurework.json` | `Rank_Uncovered` (script) | the versioned, machine-readable list of the open future works: the entry point |
| `<basename>_uncovered_futurework.md` | `Rank_Uncovered` (script) | the same, for reading, values escaped |
| `<basename>_remaining_futurework.md` | `scopus-researcher` Step 9f (agent prose) | the complete verbatim statement of every open future work, counts reconciled |
| `<basename>_scientific_contribution_proposal.md` | Step 9f (agent prose) | one main contribution, secondary extensions, a traceability matrix by `fw_id` |
| `<basename>_research_map.json` | `Write_All_Outputs` (script) | nodes and edges of the map, optional context |

The statements in the first and third files are the verbatim statements of `<basename>_corpus_futurework.json`
(`extract-futureworks`, mode mine). A consumer that quotes one checks it against that file.

## `<basename>_uncovered_futurework.json`, `schema_version` 1

Top level: `schema_version` (int), `basename`, `counts`, `ranked`, `unrated`, `unjudgeable`.

`counts` is measured on future-work rows: `uncovered`, `partially_covered`, `remaining` (their sum, the
Step 9f rule), then `ranked_groups` (one per recurrence group), `unrated`, `unjudgeable`. A consumer
checks `remaining = uncovered + partially_covered` and refuses a file where it does not hold.

One row of `ranked` or `unrated` or `unjudgeable`:

| Field | Meaning |
|---|---|
| `fw_id` | the key. Stable across the corpus file, the map and this file. Every hypothesis cites it |
| `citekey`, `statement`, `category` | the source paper, the verbatim statement, the cue label |
| `status` | the agent's FINAL status: `uncovered`, `partially-covered` or `unjudgeable` |
| `covering_citekey` | for `partially-covered`, the later or same-year paper that covers part of it, else empty |
| `reason` | the agent's reason for the status, in the manuscript's language |
| `effort`, `impact` | the 1 to 5 ratings (0 means not rated: the row is in `unrated`) |
| `recurrence` | how many papers state the same future work (one ranked row per group) |
| `front_layer` | Pareto front layer: 1 is beaten by no other open item on low effort and high impact |
| `pareto_score` | `impact / effort` times the recurrence multiplier (0 when not rated) |
| `confidence` | `normal` or `low` |
| `confidence_reasons` | `unchecked_papers`: readable later papers were not all checked (`unchecked_citekeys` lists them). `no_later_paper_in_corpus`: no later paper exists in the corpus, so the item is open because the corpus ends, not because evidence was found |
| `partial_candidates` | near misses: papers compared whose overlap stayed under the threshold |
| `unchecked_citekeys` | later or same-year papers whose full text is missing |

Rows are ordered by `front_layer`, then `pareto_score` (high first), then `fw_id`: two runs on the same
input give the same file.

## Rules for the consumer

1. Every hypothesis binds to a `fw_id` and carries its `status`, `front_layer` and `confidence` into its
   provenance. A hypothesis with no `fw_id` is an orphan (Issue 113, rule HG3).
2. The Pareto order ranks opportunities. It is a floor and an ordering, never a merit score of a
   hypothesis (Issue 113, rule HG4).
3. `partially-covered`: claim only the residual. `covering_citekey` and `reason` say what is already covered.
4. `confidence: low` is stated in the hypothesis, with its reason. A frontier item (`no_later_paper_in_corpus`)
   is not evidence that nobody has done the work, only that this corpus stops there.
5. `unrated` and `unjudgeable` rows support no hypothesis until the rating or the judgement is supplied.
6. Absence from the corpus never proves worldwide novelty. The novelty check against Scopus is Step 11
   of `scopus-researcher`, not this file.
7. Refuse a `schema_version` the consumer does not know (a higher number is a refusal, not a best effort).

## Provenance block of a hypothesis (settled by Issue 113)

`{"future_work_row": "<basename>:<fw_id>", "handoff": "<basename>_uncovered_futurework.json",
"schema_version": 1, "status": "...", "front_layer": 1, "confidence": "low",
"confidence_reasons": ["unchecked_papers"], "covering_citekey": "", "covering_quote": ""}`

The values other than `covering_quote` are copied from the row, never typed. `covering_quote` is the verbatim sentence of
`covering_citekey` in `contributions.json`, required for a `partially-covered` item. The register schema is
in `design-hypothesis/references/hypothesis-protocol.md`, section 4. The block adds no field to this file's
schema, so `handoff_schema_version` does not change.

## Producing the files, in order

`Load_Corpus` then `Match_Coverage`, the agent judges, `Apply_Judgements` records the final statuses
(it refuses an unknown, unreasoned or inconsistent judgement), then `Compute_Layout`,
`Write_All_Outputs` and `Rank_Uncovered`. Step 9f then writes the two agent files.

## Versioning

`handoff_schema_version` lives in `scripts/map_config.json`. Adding a field does not change it. Removing a
field or changing its meaning raises it, and this file changes in the same commit.
