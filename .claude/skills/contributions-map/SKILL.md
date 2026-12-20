---
name: contributions-map
description: "Map the future works of a review corpus that no later contribution covers, draw the interactive map, and rank the open ones. It validates date-aware coverage, visualises the uncovered future works (interactive HTML + TikZ via drawio2tikz), and ranks them Pareto 80/20 as a handoff to the hypothesis-design agent (ResearchTools issue #113). No hypothesis is formulated here. Runs at the end of extract-futureworks mode mine, on its corpus_futurework.json and .md plus the contributions.json of extract-contributions, and is hosted by scopus-researcher Step 9e (after the Pareto matrix 9d, before hypothesis generation 10)."
---
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-19
-->

# contributions-map

## Purpose

Reuse the literature-review extractions — the corpus future-works table
from `extract-futureworks` (mode `mine`) and the contributions data from
`extract-contributions` (mode `mine`) — to build a visual cartography of
the research domains of a corpus: main research axes, overlap zones
between scientific domains, and the future works that have NOT been
covered by later published contributions. The map makes the remaining
scientific contributions and the next research axes visible at a glance.

This skill does NOT redo what `scopus-researcher` already does: it does
not write the gap map (Step 9b), the coverage matrix (9c), the Pareto
contribution matrix (9d), hypotheses (Step 10), comparison tables (10b),
novelty validation (11), contribution validation and traceability (12),
or objectives (13). It supplies the date-aware coverage evidence that
feeds Step 9b, the visual map that no step produces, and the ranked list
of uncovered future works that feeds Step 10.

## Inputs (never re-extracted, never invented)

- `<basename>_corpus_futurework.json` — one row per stated future-work
  item: `fw_id`, `citekey`, `year`, `statement` (verbatim), `category`,
  `effort` (1-5), `impact` (1-5).
- `contributions.json` — one entry per paper: `citekey`, `year`,
  `status` (`ok` / `no-contribution` / `empty` / `unreadable`),
  `sentences` with `kind`, `marker`, `position`, `text`.
- `<basename>.bib` — paper years, used only as a fallback when a JSON
  entry has no year. A year missing from both the JSON and the `.bib`
  raises an error naming the file and the citation key; a year is never
  invented.

## Coverage statuses

For each future work, the script proposes one status; the calling agent
judges the semantic match and decides the final status:

- `candidate-covered` — a contribution from a later year (year > FW
  year) overlaps the future work above the threshold. Only a later year
  can cover; a same-year contribution is `candidate-partial` at best.
- `candidate-partial` — same-year contribution overlapping above the
  threshold.
- `uncovered` — no later or same-year contribution overlaps.
- `unjudgeable` — the future-work paper has no full text
  (`unreadable` / `empty`), the statement carries no content words, or
  no readable later-or-same-year paper could be checked at all. Without
  a verbatim source sentence on both sides, a future work stays
  `unjudgeable`, never `covered`. A retrieval gap is never
  `no-contribution`. Later or same-year papers whose full text is
  missing are listed explicitly in the coverage row
  (`unchecked_citekeys`).

A paper never covers its own future work: the source paper is excluded
from the candidates. Recurrent future works — the same work stated in
different words (token overlap at or above 0.5, see
`references/map-protocol.md`) — share their group's status and weigh
more in the ranking; each keeps its own `fw_id`.

## Agent-judgement boundary

Scripts propose, the agent decides. The scripts supply candidate pairs
(normalised keyword/category overlap, Jaccard threshold 0.34) and
two-dimensional coordinates (truncated SVD, see
`references/map-protocol.md`). The agent judges whether a candidate pair
is a real semantic match, names the axes from the hint terms (the script
only emits `name_hint_terms`), and writes all prose. Map distances are a
reading aid, not a calibrated measure of scientific proximity.

## Outputs

- `<basename>_research_map.json` — nodes (axes, concepts, papers,
  future works, contributions), typed edges (`covers`,
  `partially-covers`, `belongs-to`, `overlaps`), 2D coordinates, per-FW
  status.
- `<basename>_research_map.html` — the interactive viewer, one standalone
  file with no server and no external resource (`scripts/viewer.py` fills
  `scripts/viewer_template.html`). Axis zones, paper nodes, coverage edges
  and future-work nodes; a settings panel (display and four force
  sliders), wheel zoom, drag of a node or a whole cloud, a detail bubble
  with the verbatim sentence, rotation of a cloud (double-click in its
  empty space, then drag the arc), TikZ export from the positions, and a
  button that drafts contribution text from the open future works through
  an Ollama server (the page calls the address typed in its field,
  `http://127.0.0.1:11434` by default, never exercised against a real
  Ollama here; the Python scripts never touch the network). The verbatim future-work sentences also stay as a
  static table at the end of the page (one row per future work, id
  `#<fw_id>`, status written as text): it is the reading path without
  JavaScript. Uncovered items are red, covered green, partially-covered
  orange, and always also labelled in text, never by colour alone. The
  layout is saved in the browser only when the user clicks the save
  button, under the key `cmv-map-layout-v2:<basename>`, so two maps in one
  browser never share positions.
- `<basename>_research_map.drawio` — the editable original of the map
  (nodes as shapes, edges as connectors, one group cell per axis).
- `<basename>_research_map.tex` — TikZ fragment produced from the
  `.drawio` by the existing `drawio2tikz` skill (see
  `references/drawio2tikz-usage.md`). Label `fig:research-map`.
- `<basename>_uncovered_futurework.json` + `.md` — the OPEN future works
  (`uncovered` and `partially-covered`, the Step 9f rule) ranked by one
  rule held in `scripts/map_config.json`: Pareto front layer first (no other
  open item beats it on low effort and high impact), then `impact / effort`
  times the recurrence multiplier, then `fw_id`. Each row carries citekey,
  verbatim statement, status, covering paper and the agent's reason, effort,
  impact, recurrence, partial candidates (near misses under the threshold),
  and a confidence (`low` when readable later papers were not all checked or
  when no later paper exists in the corpus). Items with no rating are listed
  apart in `unrated`, never defaulted, and `unjudgeable` ones apart, never
  ranked. The JSON is an object with a `schema_version`: it is the versioned
  ENTRY POINT of the hypothesis-design agent (ResearchTools issue #113), see
  `references/handoff-contract.md`. No hypothesis, objective or methodology
  is formulated here.

An optional VOSviewer export (`.net` co-occurrence file) is documented
in `references/map-protocol.md` but not shipped as code.

## Usage

Drive the Python API from the skill's `scripts/` directory, in order:

```python
from merge_inputs import Load_Corpus
from coverage import Apply_Judgements, Match_Coverage, Build_Coverage_Table
from axes import Compute_Layout
from render_map import Write_All_Outputs
from rank_uncovered import Rank_Uncovered

corpus = Load_Corpus("refs/review_corpus_futurework.json",
                     "refs/contributions.json", "refs/review.bib")
proposed = Match_Coverage(corpus)          # candidates only, with evidence
# The agent judges each future work: {fw_id: {"status", "covering_citekey", "reason"}}
coverage = Apply_Judgements(corpus, proposed, judgements)
layout = Compute_Layout(corpus, coverage)
Write_All_Outputs(corpus, coverage, layout, "review", "out/")
Rank_Uncovered(corpus, coverage, "review", "out/")
```

`Match_Coverage` keeps its candidate evidence (`considered_candidates`,
`unchecked_citekeys`, `checked_count`) even when it proposes `unjudgeable`
because the source paper has no readable entry, so the agent can override with
the evidence in hand. `Apply_Judgements` is the one place where a decision
enters: it returns new rows with the final status, covering paper and reason,
and raises a `ValueError` naming the future work for a missing, unknown or
unreasoned judgement, a covering paper absent from the corpus, the future
work's own paper, or one that is not strictly later (`covered`).

The decision values (overlap thresholds, recurrence bonus, rating range, the
statuses that count as open, the hand-off schema version) are in
`scripts/map_config.json` with their unit and provenance; a missing key is an
error naming the key and the file. Measured 2026-12-19 on a real corpus of 11
future works: the coverage threshold is insensitive from 0.20 to 0.60, and the
agent overrode the `unjudgeable` proposal 8 times, which is why the evidence
above is now kept.

`python scripts/rank_uncovered.py rank --fw <basename>_corpus_futurework.json
--out ranking.json` applies the same ranking rule to the rows of
`extract-futureworks` before any coverage exists (its Step 4). Exit 0 on
success, 2 on a refusal with nothing written.

`Write_All_Outputs(..., covering=None)` accepts an optional mapping from a
future-work id to the id of the contribution sentence that covers it. Pass it
only on coverage rows whose status is final (`covered` or
`partially-covered`, never a `candidate-` status): the arrow then runs from
the covering sentence to the future work instead of from the future work to
the paper, in the HTML only (the saved JSON map keeps the paper-level edges).
`viewer.Apply_Covering` raises a `ValueError` naming the future-work id when
the entry is not a future work, has no final status, names a node that is not
a contribution sentence, names a sentence of the future work's own paper or
of a paper other than the edge's target, has no year, is not later (covered)
or earlier (partially-covered), or has no single matching edge.

Then judge the candidate pairs, name the axes, and write the review
prose (including the two sentences that cite Figure `fig:research-map`,
per the `scientific-writing` float rules).

## Entry point for the hypothesis skill (Issue 113)

The [design-hypothesis](../design-hypothesis/SKILL.md) skill (called at Step 10 of scopus-researcher,
and by litreview-updater after its Step 5c re-map) starts from `<basename>_uncovered_futurework.json`
(`schema_version` 1), the Step 9f files `<basename>_remaining_futurework.md` and
`<basename>_scientific_contribution_proposal.md`, and the contract in
`references/handoff-contract.md`: fields, the rules a consumer follows (bind every
hypothesis to a `fw_id`, claim only the residual of a partial item, state a low
confidence, never read absence from the corpus as worldwide novelty), and the
versioning rule.

## Rules

- Never invent a future work, a contribution, or a link. Every node,
  edge and ranked item cites a `citekey` and a verbatim source sentence.
- Never formulate a hypothesis here. Hypotheses belong to the
  `design-hypothesis` skill (issue #113).
- No network access at runtime; Python 3 standard library plus optional
  `numpy` (a deterministic pure-Python fallback is built in).
- No new PDF or text extraction in this skill; reuse `download_pdf.py`,
  `extract_text.py`, `extract-futureworks` and `extract-contributions`.
