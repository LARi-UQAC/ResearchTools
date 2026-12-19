# Map Protocol — contributions-map
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-19
-->

## Coverage rule

A future work stated by a paper of year Y is covered only by a
contribution from a paper of year strictly greater than Y. A contribution
from the same year is `candidate-partial` at best. The script proposes
candidate pairs by normalised keyword/category overlap (Jaccard on
`Normalize_Text`d tokens, threshold `COVERAGE_OVERLAP_THRESHOLD = 0.34`,
documented in `scripts/coverage.py`); the calling agent judges the
semantic match and decides `covered` / `partially-covered` / `uncovered` /
`unjudgeable`.

Without a verbatim source sentence on both sides, a future work stays
`unjudgeable` — never `covered` by default. A retrieval gap
(`unreadable` / `empty`) is never `no-contribution`.

A paper never covers its own future work: the source paper is excluded
from the candidates. A future work whose statement carries no content
words is `unjudgeable`, not `uncovered`.

When later or same-year papers exist whose full text is missing, they
are listed explicitly in the coverage row (`unchecked_citekeys`) — never
silently counted as having no contribution. The future work is
`unjudgeable` only when no readable later-or-same-year paper could be
checked at all; when readable papers were checked and none matched, it
is `uncovered` with the unchecked papers still listed for the agent. A
paper with status `no-contribution` was retrieved and read, so it counts
as checked and simply scores 0.0.

## Recurrence

Future works group when the Jaccard overlap of their normalised
statement tokens plus category reaches `GROUPING_OVERLAP_THRESHOLD =
0.5`, so the same work stated in different words is one group. An empty
normalised statement never groups. Every future work keeps its own
`fw_id` and gets its own coverage row; members of a group share the
representative's status, so the coverage table and the renders always
agree. The representative's `effort` / `impact` are used for the
Pareto score (first seen wins). Recurrence multiplies the Pareto score
by `1 + 0.25 * (recurrence - 1)`. A future work recurring across several
papers weighs more: it is a high-value opportunity, not several
unrelated gaps.

## Pareto formula

The Pareto value is the existing `extract-futureworks` protocol rule
(`impact / effort`, Step 4 of `futureworks-protocol.md`), reused here and
applied only to the uncovered subset: `pareto_score = impact / effort`
(effort 0 treated as 1), times the recurrence multiplier above. Stable
sort: score descending, then `fw_id` ascending. Only `uncovered` future
works are ranked; `unjudgeable` items are listed separately, never ranked.

## Axis-naming rule

The script computes a two-dimensional layout (truncated SVD of the
paper-by-concept matrix; concepts are normalised keywords, future-work
categories and contribution kinds) and emits only `name_hint_terms` per
axis. The agent names the axes from those terms and from the papers in
each axis. Axis names must come from the corpus, never from the agent's
general knowledge.

Warning: two-dimensional distances on the map are a reading aid, not a
calibrated measure of scientific proximity. Do not report a distance
between two nodes as a measured similarity.

## Figure rules

- The interactive HTML map and the static TikZ figure are distinct
  deliverables; hover is not a substitute for labels.
- Colour is never the only encoding: uncovered is red, covered green,
  partially-covered orange, and every item is also labelled in text.
- Missing values are shown explicitly, never silently connected or hidden.
- The TikZ figure follows the `scientific-writing` float rules: label
  `fig:research-map`, cited in the text with `\ref`, at least two
  explanatory sentences per figure.

## Normalisation

`Normalize_Text` lowercases, strips accents and punctuation, and drops
a fixed list of English function words (`STOPWORDS` in
`scripts/map_common.py`: articles, prepositions, pronouns, auxiliaries).
Matching, recurrence grouping and axis terms therefore compare content
words only. Verbatim statements in the outputs keep their original
words, accents and punctuation.

## Map contents

The JSON map holds five node types: `future_work`, `paper`, `axis`,
`concept` (one node per content token, placed at the centroid of the
nodes that use it) and `contribution` (one node per contribution
sentence, placed on its paper). The HTML is the interactive viewer: it
draws the axis zones, the paper nodes, the coverage edges and the
future-work nodes from the JSON map, and shows a node's verbatim sentence
in a detail bubble. The sentences also stay in a static table at the end
of the page, one row per future work with id `#<fw_id>` and its status as
text, for reading without JavaScript. The `.drawio` file holds one group
cell per axis, bounding its member vertices.

Two deliberate differences from the viewer as first validated in the
example generator: the browser key of the saved layout carries the
basename (`cmv-map-layout-v2:<basename>`), and the JSON is escaped for a
`<script>` element so a verbatim sentence cannot end the data block. The
viewer has been checked here by its output only (the data block parses to
the saved JSON map, the controls are present, no placeholder is left),
not in a real browser.

## Handoff contract (ResearchTools issue #113)

This skill formulates NO hypothesis, objective or methodology. The file
`<basename>_uncovered_futurework.md` (+ `.json`) is the input of the
hypothesis-design agent, which derives the main objective, the objectives
and the three hypothesis types (simplification, working, scientific).
Theoretical concepts that could be improved are recorded only as a
column of that handoff table (the concept concerned), without development.

## Supported corpus size

The skill is built for literature-review corpora of tens to a few
hundred papers. Inputs larger than 50 MB are refused before reading,
and corpora over 5,000 nodes (papers plus future works,
`MAX_CORPUS_NODES`) are refused before the grouping and layout passes.
Beyond a few hundred papers the pure-Python layout fallback (used only
when `numpy` is absent) becomes slow, and it refuses corpora over
1,000 nodes outright (`FALLBACK_NODE_LIMIT`) — install `numpy` for
larger corpora. With `numpy` installed the layout stays fast at that
scale. Effort and impact follow the `extract-futureworks` protocol
range (1–5, 0 meaning "not scored").

## VOSviewer export (optional, not shipped as code)

A `.net` co-occurrence export can be derived from
`<basename>_research_map.json` (nodes as vertices, `belongs-to` edges as
links, edge weights from shared concepts). It is documentation, not a
script: a full exporter would exceed the skill's test budget.
