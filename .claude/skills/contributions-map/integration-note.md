# Integration Note — Step 9e for scopus-researcher.md
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-19
-->

Martin: paste the paragraph below into `.claude/agents/scopus-researcher.md`
as Step 9e, after Step 9d (Pareto matrix) and before Step 10 (hypothesis
generation). Nothing is pushed from here.

---

### Step 9e — Research map (contributions-map)

Invoke the `contributions-map` skill on the corpus future-works
table (Step 3b-FW) and the contributions data (Step 3b-CIT). It validates
date-aware coverage — a future work of year Y is covered only by a
contribution of year > Y — and produces the visual research map
(interactive HTML plus TikZ figure `fig:research-map`, via the
`drawio2tikz` skill) with research axes, overlap zones and the future
works that remain uncovered. Judge the candidate pairs it proposes,
name the axes from its hint terms, and use its ranked uncovered list as
the input of Step 10. If the future-works or contributions inputs are
absent, write `[MAP SKIPPED: <reason>]` and continue without the map.
