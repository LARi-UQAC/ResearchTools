---
name: design-hypothesis
description: "Design typed hypotheses (scientific, simplification, statistical, working) from the open future works of a review, and register them. Each stays traceable from the literature gap to the conclusion of the paper that tests it, in one derivation order: a scientific hypothesis raised when the review cannot explain the problem with current theory, then the simplification hypothesis (what a model neglects, to what tolerance), the statistical hypothesis (H0/H1, test, effect size, power) and the working hypothesis (the route a plan runs on while unknowns stay open). Three modes. Mode classify turns the open future works that contributions-map found (the hand-off file uncovered_futurework.json) into scientific hypotheses bound to their fw_id. Mode derive builds the simplification, statistical and working hypotheses a named methodology needs. Mode audit reconciles a manuscript's hypotheses against its own conclusion. Owns one register, hypotheses.register.json with its Markdown twin, and a validator for it. Called by scopus-researcher at Step 10 and by litreview-updater at Step 5c, after extract-futureworks, extract-contributions and contributions-map. Trigger on: design hypotheses, write the hypotheses, hypothesis register, from the uncovered future works, scientific hypothesis, simplification hypothesis, working hypothesis, statistical hypothesis, H0 H1, hypotheses of the methodology, are the hypotheses confirmed in the conclusion, hypothese scientifique, hypothese de travail, hypothese de simplification, hypothese statistique."
---
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin Otis
Created: 2026-12-19
-->

# Hypothesis design (four kinds, one register)

## Purpose

A review finds what remains open. This skill turns that residue into hypotheses a paper can test, and keeps
each one traceable to the future work that raised it, through the methodology, to the conclusion that
confirms or infirms it. A hypothesis is a proposal to be challenged, never a finding.

The scientific contributions it starts from are the difference between two extractions:
a future work stated by one paper (`extract-futureworks`, mode mine) that no later paper states as a
contribution (`extract-contributions`, mode mine). `contributions-map` computes that difference once, with
date-aware coverage. This skill never recomputes it, never reads a PDF, and reads `contributions.json` only
to quote the sentence that already covers part of an item.

The full pipeline, the register schema, the rules and the flag catalogue are in
[references/hypothesis-protocol.md](references/hypothesis-protocol.md). The domain profiles are in
[references/domain-profiles.md](references/domain-profiles.md). The input contract is the one of
[contributions-map](../contributions-map/references/handoff-contract.md), which is not restated here.
Read the protocol before using this skill.

## The four kinds and their derivation order

| Kind | Born when | Asserts | Settled by | Lives in |
|---|---|---|---|---|
| Scientific | the review cannot explain the problem with current theory | a causal or mechanistic claim | derive a prediction, measure, confirm or infirm | Introduction, Methodology, Results, Discussion, Conclusion |
| Simplification | the methodology needs a tractable model | neglecting term X moves output Y by less than tolerance T | quantify X against the fuller model | Methodology, Results, Discussion |
| Statistical | the scientific claim must survive chance and confounding | H0, H1, test, effect size, power | reject or fail to reject H0 at a stated level | Methodology, Results |
| Working | the project must be steerable while unknowns stay open | route R reaches goal G | goal reached, or the route dropped and recorded | plan, `progress.md`, grant body |

The derivation is one way. A gap gives a scientific hypothesis. Inside the methodology the scientific
hypothesis gives its simplification and statistical children. A working hypothesis spans the project timeline.
A sub-hypothesis never becomes the claim the paper concludes on.

## When to call it

| Moment | Mode | Called by | Reads | Writes |
|---|---|---|---|---|
| After Step 9f of the review, at Step 10 | classify | `scopus-researcher` | `<basename>_uncovered_futurework.json`, Step 9f files, gap map, Pareto matrix | `<basename>_hypotheses.register.json`, `<basename>_hypotheses.md` |
| When Step 10 names a method, at Step 10c | derive | `scopus-researcher` | the register and the named method | child records in the same register |
| Steps 11 and 12 | none | `scopus-researcher` | the register | evidence status and traceability columns, written by the agent |
| Step 5c and 6 of an update, after the re-map | recheck (read only) | `litreview-updater` | the baseline register, the new and the baseline hand-off files | a list of records `possibly-preempted` or `unchanged`, no register edit |
| A manuscript exists | audit | by hand or an auditor | the manuscript and the register | `hypotheses_<basename>.report.md` |

No hand-off file means no call: write `[HYP SKIPPED: <reason>]` and continue. Absence is never filled by
invention.

## Modes

### classify

Input: the hand-off JSON (`schema_version` 1), the two Step 9f files, optionally the research map JSON, the
gap map and the Pareto matrix. Refuse an unknown schema version and a file whose counts do not reconcile.
For each open item worth a hypothesis, write one scientific record bound to its `fw_id`, copying the
provenance block from the hand-off row (status, front layer, confidence and its reasons), never typing it.
For a partially covered item claim only the residual and quote the covering sentence verbatim from
`contributions.json`. A row listed as unrated or unjudgeable supports no record. Add the working and
statistical skeletons the scientific record needs. Then run the validator.

### derive

Input: the register and a named methodology, plan or Method section. For each scientific record write the
statistical hypothesis that makes it rejectable, the simplification hypotheses the model rests on (each with
a numeric tolerance bound to a domain value from the active profile), and the working hypotheses of the
open unknowns, each with an owner and a revisit trigger. A model assumption used but never stated is
flagged, not silently registered.

### audit

Input: a `.tex` or `.md` manuscript. Resolve `\input{}` and `\include{}` up to three levels, read the merged
document with `extract_text.py --section-scan` (shared with `extract-statistic`), locate every stated
hypothesis, classify it and check the IMRAD contract of the protocol. Output
`hypotheses_<basename>.report.md` and a list of `[DH ...]` flags. Never modify the manuscript.

## Validator

`scripts/validate_register.py check <register.json>` verifies the register against the mechanical rules of
the protocol. `check-handoff <register.json> <uncovered_futurework.json>` verifies the binding to the
hand-off. Exit 0 clean, 2 a violation listed as JSON, 1 an unreadable or unsafe input. Run both after
classify and after derive and quote the exit codes.

## Boundaries

- No deliberation panel here. The host agent runs its one panel on its near-final output and the findings
  of this skill are merged into the host plan.
- No Scopus search here. Novelty against the literature is Step 11 of `scopus-researcher`, which is the only
  step allowed to move a record's evidence status past search-incomplete.
- No score, rank or selection of hypotheses. The front layer and Pareto score of the hand-off are the rank of
  the opportunity, copied as provenance, and never a merit of the hypothesis.
- Not for ideation unanchored to a review, a plan or a manuscript. Every record names where it came from.

## Prerequisites

- A finished review with the hand-off file (classify), a named methodology (derive), or a manuscript (audit).
- The active profile: `active_profile` in `.claude/CLAUDE.md`, data in `profiles/<name>.yaml`. Engineering is
  the default, cosmetic is shipped, any other domain runs the generic core and says so.
- A Markdown or PDF backend for audit, shared with `extract-statistic`: see
  `.claude/skills/extract-statistic/scripts/requirements.txt`. A missing backend degrades to abstract-level
  reading and is flagged.

## Key rules

- Answer in the language of the work. Follow the writing hygiene of
  `scientific-writing/references/writing_principles.md`: straight quotes, no em dash, no invisible character.
- Never invent a hypothesis, gap, mechanism, prediction, tolerance, citation or number. Missing is recorded
  as missing and flagged.
- One kind per record. Kinds never collapse into one sentence.
- A scientific hypothesis is confirmed, infirmed or left indeterminate with its cause, never proved. Support
  for one candidate does not eliminate rivals.
- Absence from the corpus is never worldwide novelty. Say "not located within the documented search".
- Every record binds to a `fw_id`, a gap, a Pareto cell or a plan goal, or it is flagged as an orphan.
- Inspiration: the K-Dense hypothesis-generation skill and its neighbours, and the co-researcher
  hypothesis-testing skill. Acknowledged in section 8 of the protocol, not a citation of a manuscript.
- Statistics arithmetic is delegated to `extract-statistic`, which owns test selection and power.
