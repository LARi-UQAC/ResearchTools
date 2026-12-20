# Hypothesis protocol: kinds, modes, register, rules, flags
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin Otis
Created: 2026-12-19
-->

The entry point is `SKILL.md`. This file is the full pipeline. It states the four kinds, the three modes step
by step, the frozen register schema, the IMRAD contract, the rule catalogue (50 rules) and the flag catalogue
(17 flags). The register schema below is the contract of `scripts/validate_register.py`: a field renamed here
is renamed there in the same commit.

The rule ids HG, HS, HM, HW, HT, HR and HC are this skill's design rules. They are unrelated to the repository
rules R0 to R41 and to the sentence rules R1.x and R2.x of `scientific-writing`. Sources in brackets: KD is
the K-Dense hypothesis-generation skill, KD-X its four neighbours (experimental-design,
scientific-brainstorming, scientific-critical-thinking, statistical-power), CR the co-researcher
hypothesis-testing skill, RP the repository norms, IM the IMRAD and extract-* protocols, CH the hand-off
contract, OW the owner. K-Dense and co-researcher are acknowledged as inspiration in section 8.

## 1. The four kinds

A hypothesis is a proposal to be challenged. It is never a fact, a recommendation or a conclusion already
reached. Each record carries exactly one `kind`.

### Scientific

A causal or mechanistic claim, raised only when the review cannot explain the problem with the theory it
found. It is the claim the paper concludes on.

- It names variables, direction and conditions. A relation between friction amplitude and payload outside the
  range of a Coulomb model is one. "We will improve vibration" is not.
- It is written before the test, from the gap, and predicts an observable that a rival account would not.
- It is falsifiable: some measurement would count against it.
- Its outcome is `confirmed`, `infirmation` or `indeterminate`. It is never proved.

### Simplification

An assumption that lets a physical phenomenon be modelled by solvable equations. It states what is neglected
and to what tolerance: term X is neglected, under conditions C its contribution to output Y stays below T.

- T is bound to a value the field already agrees on (accuracy specification, sensor resolution, stability
  margin, drift budget), never to "negligible".
- It is defended by measurement: the neglected term is quantified against the fuller model, or the check is
  recorded as pending.
- It is auxiliary. It makes a scientific hypothesis computable and never becomes the claim of the paper.

### Statistical

The operational face of one scientific hypothesis, not a fifth claim: `H0`, `H1`, the named test with its
assumptions checked, the significance level, the planned effect size with its provenance, the sample-size
justification and the independent experimental unit. Arithmetic is delegated to `extract-statistic`.
Failing to reject H0 is not equivalence.

### Working

The route a plan assumes while an outcome is unknown: assume route R reaches goal G and revisit if milestone M
slips. It belongs to `plan<N>.md`, `progress.md` and the grant body. It is settled by reaching the goal or by
dropping the route and recording the drop. It is never published as a finding.

## 2. Derivation order

```
gap (hand-off row, fw_id)
  +-- SCIENTIFIC           the claim to test
        +-- SIMPLIFICATION  a model that can be computed       (derive)
        +-- STATISTICAL     a test that can reject the claim   (classify skeleton, derive detail)
  +-- WORKING               one per open unknown, across the timeline
```

Derivation flows downward only. A sub-hypothesis that appears as the conclusion of the paper is
`DH DERIVATION-UPSTREAM`.

## 3. Modes, step by step

### classify

1. Load the hand-off JSON. Refuse an unknown `schema_version` and a file where `remaining` is not
   `uncovered` plus `partially_covered` (HC7). Stop with exit 2, no best effort.
2. Read `<basename>_remaining_futurework.md` and `<basename>_scientific_contribution_proposal.md`. The
   statements in them equal the statements of `<basename>_corpus_futurework.json`: quote from there.
3. Choose the open items that justify a hypothesis. Rows in `unrated` or `unjudgeable` support none (HC5).
   A recurrence group is bound once, by its ranked row (HC8).
4. For each chosen row write one scientific record. Copy `future_work_row`, `handoff`, `schema_version`,
   `status`, `front_layer`, `confidence` and `confidence_reasons` from the row (HC1, HC2, HC4). For a
   `partially-covered` row state only the residual in `residual` and put the covering sentence, verbatim from
   `contributions.json` for `covering_citekey`, in `covering_quote` (HC3).
5. Add the statistical skeleton of each scientific record (`H0`, `H1`, test name) and the working
   hypotheses of the open unknowns. Mark `origin` honestly: an LLM candidate is `ai-assisted`, never
   relabelled human (HG9).
6. Set `evidence_status` to `search-incomplete` for every record. Only Step 11 of `scopus-researcher` moves it
   (HC6).
7. Write `<basename>_hypotheses.register.json` and `<basename>_hypotheses.md`, run
   `validate_register.py check` then `check-handoff`, quote both exit codes.

### derive

1. Read the register and the named methodology, plan or Method section.
2. For each scientific record, complete the statistical hypothesis (HT1 to HT7) and add the simplification
   hypotheses the model rests on (HM1 to HM6). A used but unstated assumption is `DH SILENT-ASSUMPTION`.
3. For each open unknown add a working hypothesis with its route, goal, milestone, owner and revisit trigger
   (HW1 to HW4). A plan with none and no justification is `DH UNSTEERABLE`.
4. Design before sample size: fix the contrast, the unit and the nuisance factors before the effect size and
   n. Dry-run every measurement pipeline on real awkward outputs before the plan freezes. Keep the minority
   view and the negative evidence: consensus of the reviewers is not truth.
5. Rewrite the same register, re-run both validator commands.

### recheck (read only, called by litreview-updater)

1. Read the baseline register and the new hand-off written by the re-map (`<basename>_up_YYYYMMDD_uncovered_futurework.json`).
2. For each record bound to a `fw_id`, compare the baseline row with the new one. A row that is now `covered`,
   or absent from the open list, makes the record `possibly-preempted`, quoting the covering sentence
   verbatim. Every other record is `unchanged`.
3. Output a list `id, fw_id, verdict, covering_citekey, covering_quote` into the CHANGELOG evidence. The
   register file is not edited, no `evidence_status` or `lifecycle` value is written, and `possibly-preempted`
   is a verdict of this list, never a register value.

### audit

1. Resolve `\input{}` and `\include{}` up to three levels, run
   `python ".claude/skills/extract-statistic/scripts/extract_text.py" text "<manuscript>" --section-scan`.
2. Locate every stated hypothesis (Introduction, Methodology, Conclusion), classify it, match it to a register
   record when one exists. The register is the source of truth, the manuscript is reconciled against it and
   never the reverse (HR1).
3. Apply the IMRAD contract of section 5 and the rules. Report selective reporting (HR3).
4. Write `hypotheses_<basename>.report.md`: a table of every located hypothesis (id, kind, where stated,
   provenance found, outcome found), then the `[DH ...]` flags. The manuscript is not edited.

## 4. Register schema (`<basename>_hypotheses.register.json`, `schema_version` 1)

The hand-off fields are defined in `contributions-map/references/handoff-contract.md` and are copied, not
redefined here.

Top level: `schema_version` (int), `basename`, `work`, `profile` (`engineering`, `cosmetic`, `generic`),
`language` (`fr`, `en`), `sources` (`handoff`, `handoff_schema_version`, `remaining_md`, `proposal_md`,
`research_map_json`, `gap_map`, `pareto_matrix`, `contributions_json`, each a file name or `none`),
`hypotheses` (list).

One record of `hypotheses`:

| Field | Content |
|---|---|
| `id` | unique. A scientific record keeps the number of its Step 10 hypothesis (`H1`, `H2`), a child is `<parent>.s1` (simplification), `<parent>.t1` (statistical), `<parent>.w1` (working), an independent working record `W1` |
| `kind` | `scientific`, `simplification`, `statistical`, `working` |
| `statement` | one testable sentence: system, conditions, variables, direction |
| `residual` | for a partially covered row, the part left open, else null |
| `derives_from` | id of the parent record, null for a scientific or an independent working record |
| `origin` | `human`, `ai-assisted`, `literature-inspired`, `mixed` |
| `formation_stage` | `independent`, `discussion`, `post-check` |
| `lifecycle` | `draft`, `evidence-bounded`, `test-ready`, `tested`, `retained`, `revised`, `challenged`, `unresolved` |
| `provenance` | `future_work_row` (`<basename>:<fw_id>`), `handoff`, `schema_version`, `status`, `front_layer`, `confidence`, `confidence_reasons`, `covering_citekey`, `covering_quote`, `gap`, `pareto_cell`, `plan_goal` (any may be null, see rules) |
| `evidence_status` | `not-checked`, `search-incomplete`, `support-located`, `challenge-located`, `mixed` |
| `predictions` | list of `{text, expected_if_focal, expected_if_rival, falsifier, boundary_conditions, prospective}` |
| `rivals` | list of competing accounts, never the focal itself |
| `null_information` | why a null result would still change a decision (scientific) |
| `test` | method and measurement, or null |
| `tolerance` | simplification: `{bound, unit, domain_value, check, check_status}`, else null |
| `statistics` | statistical: `{h0, h1, test_name, alpha, effect_size, effect_size_provenance, power_or_mde, unit, nuisance_factors}`, else null |
| `manipulation_check` | `{proxy, floor, passed}` or null |
| `owner`, `revisit_trigger` | working hypotheses and register reviews |
| `outcome` | `confirmed`, `infirmation`, `indeterminate`, `untested` |
| `outcome_cause` | the named cause when the outcome is `indeterminate` |
| `perimeter` | conditions inside which the outcome holds, or null |
| `flags` | list of `DH ...` codes |

Enums: `effect_size_provenance` is `sesoi`, `prior` or `convention-stated`. `check_status` is `done` or
`pending`. A statistical record written by `classify` is a skeleton (`h0`, `h1`, `test_name`) and the numeric
fields stay null: `alpha`, `effect_size`, its provenance and `power_or_mde` are required from lifecycle
`test-ready` on, so no number is invented at draft time (HG7). The schema has no field that scores, weights or ranks a hypothesis (HG4, HC2).

## 5. IMRAD contract (audit mode)

1. Introduction states the problem and the gap and raises the scientific hypothesis, named.
2. Related works is the review that tried to explain the problem. An unexplained residue is where a scientific
   hypothesis is expected.
3. Methodology tests it. The simplification hypotheses carry their tolerances and the statistical hypotheses
   are declared in full before the run.
4. Results report every tested hypothesis in the order of the objectives, null results included, with no
   interpretation.
5. Discussion answers the rivals and fixes the perimeter of the claim.
6. Conclusion confirms or infirms each scientific hypothesis inside that perimeter and adds a post-mortem on
   how far the result generalizes.
7. Future works re-seed the next cycle and feed `extract-futureworks` on the next project.

## 6. Rule catalogue

Each rule names its realization: a flag, a register field, a validator check, or a prose line. "Mechanical"
means `validate_register.py` enforces it. The first count is 25 of the 42 original rules, the second adds 7 of
the 8 hand-off rules, 32 of 50.

### General

- HG1 One label: exactly one `kind` per record, kinds never collapse into one sentence. [DH KIND-COLLAPSE; `kind`; mechanical] (OW)
- HG2 Proposal, not finding: `lifecycle` is a stage, never true, proven or selected winner. [`lifecycle`; mechanical] (KD, RP)
- HG3 Provenance-bound or orphan: every record names its `fw_id`, gap, Pareto cell or plan goal, or derives from a record that does. Nothing is invented. [DH ORPHAN, DH FABRICATED-GAP; `provenance`; mechanical] (RP)
- HG4 The Pareto binding is a floor inherited from the review, never a merit score. The skill never ranks, weights or selects hypotheses. [no score field; mechanical] (KD, OW)
- HG5 Statement form: one testable sentence with system, conditions, variables, direction and timeframe where relevant, no escape clause, no undefined term. [`statement`; prose] (KD)
- HG6 Novelty is bounded by the documented search: "not located within the documented search boundary", never "no prior work exists". [prose] (KD)
- HG7 No fabrication: no invented mechanism, citation, prediction, effect size or number. Missing is recorded missing. [flags; prose] (RP, KD)
- HG8 House style: the work's language, writing hygiene of `writing_principles.md`, hypothesis sentences in a manuscript obey the R1.x and R2.x composition rules. [prose] (RP)
- HG9 Anchor control: candidates are formed independently before exposure to AI output or another person's examples. Each record carries `origin` and `formation_stage`. The LLM is recorded as an origin and never laundered into an unmarked human candidate. [`origin`, `formation_stage`; mechanical] (KD-X)
- HG10 Five labels never blurred: idea, assumption, prediction, located evidence, decision. [prose] (KD-X)
- HG11 Evidence bearing is a status, not a count. A bounded search establishes coverage, never absence ("no direct evidence located", not "never studied"). [`evidence_status`; mechanical] (KD-X)

### Scientific

- HS1 Raised only on an explained residue: the gap, not taste, triggers the hypothesis. [`provenance` required; DH ORPHAN; mechanical] (OW)
- HS2 Falsifiable: the prediction declares the result incompatible under the stated assumptions. [`falsifier`; mechanical, combined with HS3 and HS4] (KD)
- HS3 Prospective: predictions are written before the target outcome is inspected, retrofitted ones are labelled exploratory. [DH RETROSPECTIVE; `prospective`; mechanical, combined] (KD)
- HS4 Discriminating: focal and rival predict observably different patterns, the focal is never its own rival. [DH NONDISCRIMINATING; `expected_if_focal`, `expected_if_rival`; mechanical, combined] (KD)
- HS5 Rivals are enumerated, may coexist, survivors of failed tests are not thereby true, and the Discussion answers them. [DH RIVAL-IGNORED; `rivals`; prose] (KD)
- HS6 Mechanism, prediction and evidence stay distinct objects: a more detailed story is not more evidence. [prose] (KD)
- HS7 A scientific record needs a statistical child before the paper is submittable and ends confirmed, infirmed or indeterminate, never silent. [DH UNTESTED-SCIENTIFIC, DH UNRESOLVED; `derives_from`, `outcome`; mechanical] (OW, IM)
- HS8 Infirmation is asymmetric: claimable only with adequate power and measurement validity, else indeterminate with `outcome_cause`. [`outcome`, `outcome_cause`; mechanical] (KD)
- HS9 Conclusions hold inside the stated perimeter, with the boundary conditions and the planned replication recorded. [DH PERIMETER-OVERRUN; `perimeter`; mechanical] (KD, IM)
- HS10 Manipulation check before the plan freezes: a measurable proxy per run with a floor, pilot runs kept out of the confirmatory sample. A study that misses its floor cannot test the hypothesis and its null is not an infirmation. [DH MANIPULATION-UNCHECKED; `manipulation_check`; mechanical] (CR, KD)
- HS11 Null information: each scientific record says why a null result would still change a decision. [`null_information`; mechanical] (KD-X)

### Simplification

- HM1 Declared neglection with a numeric tolerance bound to an agreed domain value, never "negligible". [DH NO-TOLERANCE; `tolerance`; mechanical] (KD, OW)
- HM2 Defended by measurement against the fuller model, or the check is recorded pending. [`tolerance.check_status`; prose] (OW)
- HM3 Auxiliary by construction: it never becomes the claim the paper concludes on. [DH DERIVATION-UPSTREAM; `derives_from` targets a scientific record; mechanical] (OW)
- HM4 If the assumption changes what is measured and not only its precision, it is a rival account, not a simplification. [DH KIND-COLLAPSE; prose] (KD)
- HM5 Silent modelling assumptions are surfaced at audit time as records that need a tolerance. [DH SILENT-ASSUMPTION; prose] (OW)
- HM6 Tolerances come from the domain profile, an unknown domain runs the generic core and says so. [`profile`; mechanical] (RP)

### Working

- HW1 One per open decision: route, goal served, and the milestone whose slip drops the route. [`provenance.plan_goal`, `test`; mechanical] (OW)
- HW2 Provisional outcome: goal reached or drop recorded, never published as a finding or upgraded to a scientific claim. [DH WORKING-AS-CLAIM; prose] (KD, OW)
- HW3 At least one working hypothesis per open unknown, or the absence is justified. [DH UNSTEERABLE; prose] (OW)
- HW4 Every working record and every register review names its decision owner and the event that reopens it. [`owner`, `revisit_trigger`; mechanical] (KD-X)

### Statistical

- HT1 One-to-one operationalization of a scientific hypothesis: `derives_from` is mandatory. [`derives_from`; mechanical] (OW)
- HT2 Declared in full before the run: H0 and H1 in words, named test with assumptions checked, alpha stated (an unstated 0.05 is assumed and flagged), planned effect size, sample-size justification. [`statistics`; mechanical] (IM, KD)
- HT3 Multiplicity is corrected across outcomes, models, subgroups, looks and hypotheses. [pairs with `STATS MULTIPLE TESTING UNCORRECTED`; prose] (KD)
- HT4 No overclaim: accuracy is not causation, a thresholded p is not the probability the hypothesis is true, "marginal significance" is not "trending", no universal sample-size minimum, no invented magnitude. [pairs with `STATS CAUSATION OVERCLAIM`; prose] (KD)
- HT5 Unit and replication: name the independent experimental unit, replicate at the level the factor is randomized, repeated measurements on one unit are not n. Ten trials with one specimen is n = 1. [`statistics.unit`; mechanical] (KD-X)
- HT6 Nuisance factors are named, then blocked or randomized across, with run order randomized. [`nuisance_factors`; prose] (KD-X)
- HT7 Effect-size provenance in this order: smallest effect of scientific interest, a prior or pilot estimate with its uncertainty, convention last and said so. Required n is reported over a plausible range, and post-hoc observed power is banned. [`effect_size_provenance`; mechanical] (KD-X)

### Register and paper

- HR1 The register is the single source of truth. The manuscript is reconciled against it, audit mode never edits the manuscript. [audit boundary; prose] (OW)
- HR2 Seven-part arc of section 5. [DH UNRESOLVED, DH PERIMETER-OVERRUN; `outcome` enum; mechanical] (IM, OW)
- HR3 Selective reporting is a violation: every registered hypothesis appears in the tested account, null results included. [audit path; prose] (IM, KD)

### Hand-off from contributions-map

- HC1 The orphan test is the `fw_id`: a scientific record raised from a review binds an `fw_id` present in the hand-off file. A gap or a plan goal may add provenance and never replace it. A scientific record not raised from the hand-off may stand on a gap or a Pareto cell alone (`check-handoff` then asks only that one of the three anchors exists). [DH ORPHAN, DH FABRICATED-GAP; `check-handoff`; mechanical] (CH rule 1)
- HC2 Ordering is not merit: `front_layer` and the Pareto score are copied as the rank of the opportunity, no field of the register scores a hypothesis. [no score field; mechanical] (CH rule 2)
- HC3 Partial means residual: the record states only what `covering_citekey` and `reason` leave open and quotes the covering sentence verbatim: the quote is a substring of one contribution sentence and spans at least the configured share of it (`quote_min_share`), so a fragment cannot pass. [`residual`, `covering_quote`; DH FABRICATED-GAP; mechanical] (CH rule 3)
- HC4 Low confidence travels: `confidence` and its reasons are copied unchanged and the statement says so. A frontier item means the corpus stops there, never that nobody did the work. [DH LOW-CONFIDENCE-UNSTATED; copied fields compared by `check-handoff`; mechanical] (CH rule 4)
- HC5 Unrated and unjudgeable rows support no record. [DH UNSUPPORTED-ROW; `check-handoff`; mechanical] (CH rule 5)
- HC6 Absence from the corpus is not worldwide novelty: `evidence_status` stays `search-incomplete` until Step 11 of `scopus-researcher` has run, and only that step moves it. [`evidence_status`; prose] (CH rule 6)
- HC7 An unknown `schema_version`, or counts that do not reconcile, is a refusal with exit 2, never a best effort. [`check-handoff`; mechanical] (CH rule 7)
- HC8 A recurrence group is bound once: by its ranked row and by at most one scientific record. Competing accounts of the same future work go in `rivals`. [`check-handoff`; mechanical] (OW)

Partition check: of the 42 original rules, HG1 to HG4, HG9, HG11, HS1 to HS4, HS7 to HS11, HM1, HM3, HM6,
HW1, HW4, HT1, HT2, HT5, HT7 and HR2 are mechanical (25, HS2 to HS4 counted separately), the other 17 are
prose or audit. Of the 8 hand-off rules, 7 are mechanical and HC6 is prose.

## 7. Flag catalogue (`[DH ...]`)

One line per flag: the code, the record id, the passage that triggered it. Statuses are never merged.

| Flag | Trigger |
|---|---|
| `DH ORPHAN` | a record with no provenance and no parent that has one |
| `DH FABRICATED-GAP` | a provenance or a covering quote the input artifacts do not contain |
| `DH UNSUPPORTED-ROW` | a record bound to a row listed as unrated or unjudgeable |
| `DH LOW-CONFIDENCE-UNSTATED` | a record bound to a low-confidence row whose statement does not say so |
| `DH UNTESTED-SCIENTIFIC` | a scientific record with no statistical child |
| `DH SILENT-ASSUMPTION` | a model rests on a simplification that is used and never stated |
| `DH NO-TOLERANCE` | a simplification with no numeric bound |
| `DH WORKING-AS-CLAIM` | a working hypothesis presented as a finding |
| `DH KIND-COLLAPSE` | two kinds merged in one statement |
| `DH UNSTEERABLE` | a plan with no working hypothesis and no justification |
| `DH UNRESOLVED` | a scientific hypothesis raised and never confirmed or infirmed |
| `DH PERIMETER-OVERRUN` | the Conclusion claims wider than the Discussion allows |
| `DH DERIVATION-UPSTREAM` | a sub-hypothesis promoted into the paper's claim |
| `DH RIVAL-IGNORED` | a stated rival the Discussion never answers |
| `DH RETROSPECTIVE` | a prediction written after the outcome was inspected |
| `DH NONDISCRIMINATING` | focal and rival predict the same pattern |
| `DH MANIPULATION-UNCHECKED` | a mechanism with no measurable proxy or no prespecified floor |

Every flag is triggered by at least one rule above, and every rule that has a violation form maps to a flag,
a field or a prose line.

## 8. Inspiration, and what was not adopted

This protocol was inspired by the hypothesis-generation skill of K-Dense and by four of its neighbouring
skills (experimental design, scientific brainstorming, scientific critical thinking, statistical power),
and by the hypothesis-testing skill of the co-researcher project. They are inspiration only: no text is
copied, and the four kinds, the derivation order, the hand-off binding and the engineering simplification
kind are this toolkit's own. The K-Dense authors ask that a material contribution be acknowledged with
their preprint, arXiv:2609.00065 (identifier taken from their skill text, not validated with Scopus: a
preprint is outside the approved publishers, so it is an acknowledgement here and never a `\cite{}` in a
manuscript).

Not adopted: PICO and PICOT, causal-estimand formalism, GRADE and Cochrane, ethics-board gates, a preregistration
workflow, SPIRIT and CONSORT (clinical apparatus, outside the domains of the lab), group facilitation
machinery (the adversarial role here is the deliberation panel of the host agent), a randomized-trial
taxonomy as a spine, and design-of-experiments dependencies (a possible future skill).

## 9. Validator safety model

`validate_register.py` uses the standard library only, reads explicit local paths, refuses URL-like paths and
a path that is itself a symbolic link or a junction (a link among the parent folders is accepted), caps the input size from `register_config.json`, refuses duplicate JSON keys and
NaN or Infinity, writes nothing without `--force` and writes atomically. Exit 0 is clean, 2 a violation, 1 an
unreadable or unsafe input.
