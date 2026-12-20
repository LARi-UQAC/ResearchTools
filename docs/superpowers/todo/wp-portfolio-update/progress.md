# Progress — wp-portfolio-sync recurring update mode

Spec: `spec.md` (draft, owner approval pending, 2026-12-20). Baseline ResearchTools
`main` `bfe5d24`. Marks (R26): `[ ]` not done, `[x]` done with result, `[~]` partial,
`[!]` blocked with reason. One section per plan file; the executor ticks, the auditor
writes `audit.md` only.

## plan1.md
- [ ] 1. Schema table + template
- [ ] 2. load_dataset refusal paths
- [ ] 3. public_projection (phq without consent projects normally - decision 1)
- [ ] 4. scan_for_leaks canary tests
- [ ] 5. Doc task + inventory + licence headers
- [ ] 6. Security gate (R35), bounds 3/400000/2

## plan2.md
- [ ] 1. validate_record per type
- [ ] 2. add/update/retire/publish/unpublish (no per-step approval - decision 3)
- [ ] 3. Dataset adapter + preview source: dataset + rolling window
- [ ] 4. Mapping validation (D2 regression)
- [ ] 5. Doc task + inventory + licence headers
- [ ] 6. Security gate (R35), bounds 3/500000/2

## plan3.md
- [ ] 1. Consent signal (non-blocking - decision 1)
- [ ] 2. Anti-leak scan in preview/dry-run/apply
- [ ] 3. Drift detection + state.json (anomaly -> stop and ask - decision 3)
- [ ] 4. Seeding + equivalence diff
- [ ] 5. Automated push procedure documented
- [ ] 6. Doc task + inventory + licence headers
- [ ] 7. Security gate (R35), bounds 3/600000/2

## plan4.md
- [ ] 1. Formatted snapshot of live blocks, local, DOM-equivalence (no spike site - decision 5)
- [ ] 2. Guardrail in SKILL.md (skill-local - decision 4, no R42, no editorconfig)
- [ ] 3. html_format.py + tests
- [ ] 4. Wire into render_entry + formatting_only preview flag
- [ ] 5. Reformat rollout, one page at a time, backup + read-back as measurement
- [ ] 6. Doc task + inventory + licence headers
- [ ] 7. Security gate (R35), bounds 3/400000/2

## plan5.md
- [ ] 1. Agent update flow (automated chain - decision 3)
- [ ] 2. /portfolio update command
- [ ] 3. SKILL.md consolidation
- [ ] 4. Manual + README + CHANGELOG + mirrors
- [ ] 5. End-to-end rehearsal LOCAL, fictitious data, mocked WordPress (decision 6)
- [ ] 6. Security gate (R35), bounds 2/300000/1 + full offline suite + run-all-checks,
      then branch + linked Issue + PR (owner merges)

## Owner decisions (recorded in spec.md, 2026-12-20)
- [x] 1. PHQ consent: never blocking, signal by id only; publish is the owner's per record
- [x] 2. Bounds: plan1 3/400000/2, plan2 3/500000/2, plan3 3/600000/2, plan4 3/400000/2,
      plan5 2/300000/1
- [x] 3. Update mode fully automated, report after the fact; anomalies only stop and ask;
      migration keeps its two approvals
- [x] 4. Skill-local guardrail, no R42, no .editorconfig change; separation first,
      2-space nesting second
- [x] 5. No spike/test site: page-by-page rollout on the real site, backup + read-back
- [x] 6. Branch + Issue + PR, owner merges; local rehearsal; first real entry is the proof
R39 derogation for this effort (cloud codes): granted by the owner 2026-12-20, to be logged
in IMPROVEMENTS.md and the effort's Issue.
