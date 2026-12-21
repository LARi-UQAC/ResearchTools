# Progress — wp-portfolio-sync recurring update mode
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-20
-->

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
- [x] 6. Security gate (R35), bounds raised 3->4 (owner 2026-12-21) - round 1: 9 findings (3H/2M/4L), fixed, tests failed first; round 2: 4 findings N1-N4 (+N5, a count-correction to round 1's trail, not a code finding); N1/N2 fixed, N3/N4 doc; round 3: 1 finding R3-1 (Medium), fixed; round 4 (read-only adversarial re-review of round 3's fix): 2 findings F1 (Medium, false pass through the minimum-guard) + F2 (Low, first-winner fold attribution) fixed via depth-symmetric matching, F3 accepted as documented fail-closed noise, F4 stated R10 bound. Closed at the bound: ticks 9,9,4,2 (falling, no plateau); dataset 44, wp-portfolio 268, FULL OFFLINE SUITE 276 green + .rt-green.json (2026-12-21); safe to merge: suite green, no Critical/High open, minors documented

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
      loop-freedom guard not a data threshold). CORRECTED (R35 round 3,
      R3-1b): the trail claimed the double-escaped canary test "failed
      first" on 548f1661; it did not - the canary was escape-identity and
      passed on the old code. Only the N1 pair failed first. Canary
      replaced with an &-bearing value that measurably fails on 548f1661.
- [x] audit: N3 Low (documented, not code) - YAML 1.1 coerces an unquoted
      retired.on date to a boolean key and makes the coerced date a needle that
      can false-positive fail-closed; template now says quote control dates.
- [x] audit: N4 Low (noted) - nested key validation is one level deep; docstring
      pinned; no shipped table nests deeper and the projection trims one level
      below. Plan 2 adds no deeper table.
- Round 3 (bound 3/3) verdict — commit 2336c60b — 1 Medium finding, plan 1 CANNOT
  close at the bound. Owner raised the bound to 4 rounds (2026-12-21);
  corrective commit + round-4 targeted re-review follow below.
  - FINDING R3-1 (Medium) — the N2 fix reopens the F3 hole it cites, and its canary
    is vacuous.
    (a) Needle-side regression: the fixed-point unescape went on the haystack only,
        needles stay `_normalize(item.value)` raw. A withheld value carrying
        entity-looking text (`Smith &amp; Jones Award`, `O&apos;Brien Chair`,
        `<reserved>`) is published through the renderer's single escape and now
        passes the gate undetected — the case `_normalize`'s own docstring forbids.
        The haystack moved past the needle; they no longer meet. "Widening detection
        only" is false under this asymmetry.
    (b) Vacuous canary: `Grant Office Of The hidden-Hand Fund` is escape-identity
        (probe: `html.escape(c) == c` True), so the double-escape is plain text and
        the OLD code catches it. PROBED: HEAD test file vs a byte-accurate 548f1661
        sandbox gives `FAILED (failures=2)` — only the two N1 tests fail on the old
        code; `test_double_escaped_canary_detected` PASSES on 548f1661. Same vacuity
        round 1 charged F3 with. Commit msg + ledger claim "both failed first" /
        "the double-escaped canary failed first" is FACTUALLY WRONG; trail must say
        only the N1 pair failed first.
    (c) Proven minimal fix (sandbox-verified, not yet in worktree — read-only round):
        in `scan`, add the fixed-point form alongside the raw form of every needle:
        `forms = {_normalize(item.value), _normalize(item.value, unescape=True)}`
        (min-length/exempt judged on the SHORTER form so no needle silently drops
        below the bound). Sandbox: all four probe values detected incl. the
        entity-literals; 37/37 green; termination at identity for raw needles; no
        over-refusal (widening only where the text genuinely carries the withheld
        content in a renderable form — fail-closed noise, the safe direction).
        Replace the canary with a `&`-bearing value (e.g. `R&D Hidden Hand Fund`)
        that measurably fails on 548f1661 and passes on HEAD; correct the "failed
        first" claim either way.
  - Adversarial checks that came back CLEAN: else-branch legibility (schema nests
    only financement.sources/cochercheurs; cihr_cv always emits lists; a null-valued
    bare `sources:` is now refused where it once loaded — defensible fail-closed, no
    shipped producer path newly refused); no over-refusal in the leak direction
    (needles untouched by 2336c60b, folded-haystack can only add matches); no value
    echo in the two new messages (id slug + key + index + `type().__name__` only,
    `assertNotIn("just a string", …)` confirms); all `[x] audit:` lines carry results
    (N1–N4 properly ticked); SPDX headers intact; `_UNESCAPE_MAX_PASSES` sits with
    module constants with the R0-exception note; 11/11 suites green, 261 tests, rc=0
    per file (earlier "FAIL(exit 1)" readings were PowerShell stderr-mangling
    artifacts).
  - Trail notes for closure (ride the ledger): (i) step 6's line still reads
    "round 2 clean -> closed" though round 2 produced N1–N5 and round 3 ran — rewrite;
    (ii) the double-escaped-canary-failed-first claim is wrong per (b); (iii) the
    template now lists `retired` twice (new quoted-date line + old line kept below) —
    merge.
  - RECOMMENDED DISPOSITION: one corrective commit (needle fixed-point + non-vacuous
    canary + trail corrections (b)/(i)–(iii)), then re-run the 37-test suite. Fix
    already proven in sandbox, so the extra cycle is near-zero risk and disturbs
    neither F1–F9 nor N1 itself (load-time refusal, message discipline and its two
    genuinely fail-first tests are correct as shipped).
- [x] audit: R3-1a (Medium) FIXED 2026-12-21 (round-4 cycle), FINAL DESIGN
      depth-symmetric matching (evolved twice within the round: two-form +
      min-guard first, then the round-4 re-review's F1 broke the guard):
      a withheld value and a text each reduce to EVERY entity-resolution
      depth (bounded ladder, _fold_ladder, R10), and match when any depth of
      the value is a fold of any depth of the text - so needle and haystack
      MEET at the renderer's real escape depth whichever side carries the
      entity markup. Regression tests (Smith &amp;, O&apos;) fail first on
      2336c60b ([] != [id]), pass on the fix, pass on 548f1661 (pinning the
      hole between the two).
- [x] audit: R3-1b FIXED 2026-12-21 - canary replaced with "R&D Hidden Hand Fund"
      (probed: html.escape is NOT the identity on it; the round-2 trio of the test
      file now fails 3/3 on a byte-accurate 548f1661 sandbox, was 2/3 before).
      Class comment corrected (all three fail first; the vacuity story recorded).
- [x] audit: R4-1 (round-4 re-review of the fix hunk, written fail-first against
      the intermediate guard) - the guard's premise was wrong: suppressing a
      value's under-minimum resolved fold ("&amp;amp;" -> "", "&amp; Lab" ->
      "lab") did kill the residue accusations, but the fixed-point HAYSTACK
      resolves past the raw fold too, so the raw needle could never meet it and
      the value's single-escaped publication passed UNDETECTED - a false pass
      against 548f1661 (finding F1, Medium, probe: "&amp; Lab" leaks [] on the
      guard version, caught on 548). Folded into the depth-symmetric design:
      folds below the minimum simply never enter the SEARCH (they stay
      structurally withheld; the under-minimum residue has no matching power at
      the depth where it occurs), and a value is exempt only when EVERY depth
      is short (R8: reported, never silent). test_underminimum_residue_caught_
      at_shallow_depth + test_symbol_only_value_detects_verbatim_display_not_
      residue fail first on the guard version (3 FAILs, measured
      2026-12-21), green on the fix; the innocent-page half of the second test
      keeps the original R4-1 noise class dead; positive control
      test_resolved_form_at_or_above_minimum_still_detected holds.
- [x] audit: R4-2 (same re-review, fail-first) - two needle forms of ONE value
      hitting ONE location reported the same (record, field, location) leak twice.
      Fixed with a per-(record,field,location) dedupe in scan();
      test_both_forms_matching_same_location_report_once failed first (two rows).
- [x] audit: F2 (round-4 re-review, Low, fail-first) - needles mapped fold -> ONE
      item (setdefault first-winner), so two records sharing a fold (entity-text
      value vs its plain display: "Smith &amp; Jones Award" / "Smith Jones
      Award") reported the leak against whichever record loaded first: order-
      dependent misattribution, real leak masked in the report (the gate still
      refused - the fold was searched regardless). Fixed: fold -> list of owner
      items, every owner of a matching fold reported (conservative superset -
      at fold level the two values are indistinguishable).
      test_shared_fold_reports_every_owning_record (plain record first) failed
      first on the first-winner map ("committee-f2-a" absent).
- [x] audit: F3 accepted as documented behaviour (Low/trivia, round-4 re-review) -
      an over-resolved fold that is a dictionary word ("&amp; Laboratory" ->
      "laboratory", 10 >= min) accuses an innocent page carrying the word:
      fail-closed noise, refuses a push, never leaks; within the spec's stated
      asymmetry. Recorded here so the policy, not just the code, is explicit.
- [x] audit: F4 known bound, no action (trivia) - entity-text needle at escape
      depth >= 4 passes on every version: the ladder is bounded by
      _UNESCAPE_MAX_PASSES=3 (R10) and renderers escape once; stated limit,
      not reopened.
- [x] trail corrections (i)+(iii): step-6 line rewritten (it read "round 2 clean ->
      closed" while round 2 produced N1–N4 + N5 and round 3 ran); the template's
      doubled retired entries merged into one.

## plan2.md
- [x] 1. validate_record per type - schema-driven (dataset_schema.json gained date_fields per type + control_dates at top level, shapes as DATA R6, plan 1 guards untouched): id slug, required, per-status required_by_type/required_by_subkey only when the status is known (no cascade), renderer-grammar field dates (loose [/-], month 1-12, fullmatch - a bare match let "2027-12" stop at the "1"), STRICT ISO control dates (the N3 class), nested unknown keys, publish bool-strict. 14 tests green; every message names the field, never the value (canary-not-in asserts).
- [x] 2. add/update/retire/publish/unpublish (no per-step approval - decision 3) - update_entry.py: apply_operation computes WITHOUT writing (dry-run reports exactly what would land); add validates + refuses reused ids ACROSS types (D-U1 never-reused); update merges partial by id, id pinned; retire sets publish:false + retired:{on} quoted ISO (needs --date full day); (un)publish set the flag; --yes required for a real write, --dry-run proves byte-identical file; --record through contained_path (R24); atomic write, dataset/ created for a first record; exit 0/2/1, --json success report {operation,type,id,result,records} + error_report on refusals. 13 CLI tests green; 27-file suite 295 total OK (plan 1's 44 untouched). Tests found three real bugs first: regex backtracking, missing-parent on first add, stream mixing in the harness.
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
