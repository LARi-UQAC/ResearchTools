# Progress — wp-portfolio-sync recurring update mode

Spec: `spec.md` (draft, owner approval pending, 2026-12-20). Baseline ResearchTools
`main` `bfe5d24`. Marks (R26): `[ ]` not done, `[x]` done with result, `[~]` partial,
`[!]` blocked with reason. One section per plan file; the executor ticks, the auditor
writes `audit.md` only.

## plan1.md
- [x] 1. Schema table + template - dataset_schema.json + dataset.example.yaml, fictitious one-per-type (R34); schema/renderer drift guard green
- [x] 2. load_dataset refusal paths - 8 named refusals/failures tested, values never echoed
- [x] 3. public_projection (phq without consent projects normally - decision 1) - whitelist + nested prune-then-whitelist (F1), markers fail closed (F2)
- [x] 4. scan_for_leaks canary tests - 34 green incl. escaped canary (F3) and exempt reporting
- [x] 5. Doc task + inventory + licence headers - SKILL.md dataset section, manual 06, inventory (script_inventory_check --check 0), headers 0
- [x] 6. Security gate (R35), bounds 3/400000/2 - round 1: 9 findings (3H/2M/4L), all fixed with tests that failed first; round 2 clean -> closed

- [x] audit: F1 High - selective private marker skipped the nested whitelist (unknown nested keys reached renderers AND escaped the scan). Fixed: nested keys validated at load (refusal names the key, not the value), projection applies prune-then-whitelist. Test failed first.
- [x] audit: F2 High - a malformed marker (`private: {field: 1}`) failed OPEN in public_projection; asymmetric drift refusal in private_values only. Fixed: one shared bool-strict marker contract both layers check (load + projection + scan); messages carry marker TYPE, never its content (F9c).
- [x] audit: F3 High - the scan missed withheld values appearing HTML-escaped (renderers escape every field; &#x27;/&amp; mid-needle defeated the match). Fixed: haystack side resolves entities via html.unescape before the alnum fold; needle side stays raw; escaped-canary test added. The original canary test passed vacuously against realistic output before this.
- [x] audit: F4 Medium - malformed-YAML refusal interpolated str(exc), echoing the source snippet (often a long private string). Fixed: file name + problem_mark line/column only.
- [x] audit: F5 Medium - withheld records' consent/retired payloads were excluded from the scan although D-U2 says every field. Fixed: only id/publish/private stay non-needles.
- [x] audit: F6 Low - load_schema raised FileNotFoundError while its header promised a refusal. Fixed: wrapped, names the file.
- [x] audit: F7 Low - publish truthiness differed between layers (a quoted "false" read as published by the scan). Fixed: one bool-strict _publishes helper, checked at load too.
- [x] audit: F8 Low - non-string withheld scalars (an unquoted amount) vanished without appearing as exempt. Fixed: scalars coerce to str into the needle set.
- [x] audit: F9 Low (hygiene kept deliberate): load_dataset's root= takes only dataset_root() results (docstring pinned + test); require_no_leaks discards exempt - callers that REPORT use scan() (docstrings say so, SKILL.md notes the internal-check semantics); describe() helpers added on PrivateValue/Leak so the safe form is the easy form.
- Review round 2 (tick 2/3): independent re-read of 548f1661; F1-F9 all verified CLOSED
  with adversarial probes (marker asymmetry, escaped canaries, published-record
  consent NOT entering needles, all 20 raise sites echo no value). N5 correction
  to round 1's trail: 11 of the 12 new tests failed on 48534ee; the 12th
  (dataset_root override refusal) was already tested at round 1 and is a
  regression pin, not a new failure.
- [x] audit: N1 Medium - nested item/scalar shape unvalidated: a non-mapping
      sources item or a scalar loaded clean then crashed public_projection with
      a bare AttributeError. Fixed at load (refusal names record/key/index/type,
      never the value); 2 tests, failed first (AttributeError vs refusal).
- [x] audit: N2 Low - double-escaped content defeated F3's single unescape;
      fixed to a bounded fixed-point loop (_UNESCAPE_MAX_PASSES=3, a
      loop-freedom guard not a data threshold); double-escaped canary test
      failed first.
- [x] audit: N3 Low (documented, not code) - YAML 1.1 coerces an unquoted
      retired.on date to a boolean key and makes the coerced date a needle that
      can false-positive fail-closed; template now says quote control dates.
- [x] audit: N4 Low (noted) - nested key validation is one level deep; docstring
      pinned; no shipped table nests deeper and the projection trims one level
      below. Plan 2 adds no deeper table.
- Round 3 (bound 3/3): targeted re-review of the N1/N2 fix hunk in progress
  (result appended by that round's outcome, below the plan header).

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
