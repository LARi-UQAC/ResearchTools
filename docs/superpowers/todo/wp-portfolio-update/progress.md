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
- [x] 3. Dataset adapter + preview source: dataset + rolling window - render.dataset_items: projected items only (publish:false structurally absent), renderer_keys/renderer_keys_by_type/by_subkey from dataset_schema.json (the adapter refuses an item missing or withholding a renderer key, naming id+key, never a value - F9c discipline), documented optional defaults (''/[]) instead of invention; render_entry and verify_titles.approved_titles share ONE slice seam (dataset_items_for_entry) so what renders and what the gate approves come from the same items; preview: source: dataset entries load the dataset (missing dir = named failure pointing at the seeding, exit by type), render through dataset_entry_settings, gain JSON keys source+rolled; --today (shape-validated) derives the roll year - one effective year derived deterministically (injected today_year wins, else --today, else system date; the old code left --today inert for the stale note - dead default, fixed); rolled lists recent/history crossings BY IDS ONLY, separately from record changes (decision 3); age_rolls' window math mirrors split_recent_history's inclusive rule exactly. Equivalence pinned: a seeded dataset renders BYTE-IDENTICAL recent/history blocks to the equivalent cihr.json fixtures for all four cv renderers + both distinctions subkeys. Discovered during the doc pass (folded into gate round 1): the gate's phq path - plan 2 lets phq entries reach verify_mapping for the first time, item_title didn't know section "phq", and approved_titles keys on cv_path, which in dataset mode is only a LEGACY LABEL: the gate CRASHED (WpSyncError uncaught, outside verify_mapping's own catch). Fixed: item_title learned "phq" (the student name - what render_phq bolds), both the gate and the exclusions filter translate renderer->section through render.dataset_title_section; phq split entries are title-checked, never quietly skipped (positive control: a foreign <strong> is still flagged). Test failed first (ERROR) before the fix.
- [x] 4. Mapping validation (D2 regression) + push reads the dataset - validate_mapping: unknown source spelling refused not defaulted; renderer: phq refused unless source: dataset (D2 regression kept green), dataset phq requires owner_name; mixed sources per entry allowed; load_render_settings expands {window} from recent_window and refuses an unknown placeholder by name (D-U4, caption cannot go stale). push_wp: loads the dataset iff a split entry declares source: dataset (same load, same projection - preview/dry-run/apply agree; a cv-only mapping NEVER touches dataset/, migration byte-identical incl. a missing dataset dir being nobody's business); --today flag; section_size counts projected dataset records WITHOUT a cv node (fail-first 0!=1) and keeps its cv semantics for source: cv; D2 refusal at render_entry unchanged.
- [x] 5. Doc task + inventory + licence headers - SKILL.md: dataset section rewritten from "in build" to what ships (update CLI, source: dataset, --today parity, rolled report, gate coverage), intro and D2 sentences now truthful per mode (migration unchanged), Known limitations render_phq entry updated (wired ONLY to a phq dataset entry), Workflow gains the update-mode sequence (no per-step approval - decision 3; --today on all three commands); mapping.example.yaml: {window} label, commented source: dataset entry + phq/D2 note; manual 06: section prose, stage table (render row now names update_entry.py; gate row names dataset projections; files list gains update_entry.py), suite count 11->13; script-inventory.md: update_entry.py prose + render.py adapter/schema/{window} prose + two new test lines; licence headers check ok=9; script_inventory_check --check TRUE. README deliberately untouched (plan 2's file list, unlike plan 1's; README has no skill rows - it gains its wp-portfolio row at plan 5).
- [x] 6. Security gate (R35), bounds 3/500000/2 re-init'd on this branch (plan 1's ledger reset it) - round 1: 4 findings (the phq gate crash + renderer-key/section confusion was found while consolidating docs and folded into the round), all fixed with fail-first evidence; round 2 (adversarial re-read of the round-1 fixes): 3 findings; round 3 (re-read of round 2's fix): 1 finding (Low), fixed. Ticks 4,3,1 (falling - converged AT the bound, closed without an extra cycle; every round-2/3 fix carries a measured fail-first: sandbox revert of the fix hunk, test fails on it, passes on the shipped code). Full skill suite 335 green (test_dataset_mode 26->40 across the rounds). No Critical/High open.
- [x] audit: S1-A Medium - dataset_age_rolls read the roll date from the RAW record while the renderer only ever sees the projection: a private-marked fin made the report promise a recent->history move the renderer would never make (an undated record stays recent at every year). Fixed: rolls compute on the projection. Fail-first: byte-accurate sandbox of the pre-fix loop prints the spurious roll row; the control (same record without the marker DOES roll) pins the fixture against vacuity.
- [x] audit: S1-B Medium - D-U4's derived reference year existed only in preview: push had no --today at all, so dry-run/apply could plan a DIFFERENT window than the preview showed (preview/dry-run/apply are supposed to be the same check three times). Fixed: one shared seam - render.derive_roll_year (validates, returns the year) + render.dataset_entry_settings (shifts exactly the dataset split entries) - used by both CLIs and by plan_pages per entry; push gains --today with the same refusal.
- [x] audit: S1-C (folded into round 1 count) - see task 3's phq-gate entry: gate crash path + title/section miskeying on dataset entries; fixed via item_title("phq") + dataset_title_section, tests failed first.
- [x] audit: S1-D (LOW, stated contract, not fail-first) - the adapter handed live projection containers into renderers repeatedly (one loaded dataset feeds every render of a run; render_phq's _numero/_titre precedent shows an annotating renderer would corrupt the caller's dataset). The cv path deep-copies for exactly this reason. Fixed: dataset_items deep-copies each item. HONEST NOTE: the pinning test passes on the pre-fix code too (no shipped renderer mutates those containers today) - it is a CONTRACT pin like plan 1's F9 hygiene, not a demonstrated-failure fix.
- [x] audit: S2-A Medium - the round-1 --today fix only closed the EXPLICIT case: neither CLI given --today, preview derived the SYSTEM year while push kept the mapping ref_year - the same divergence, in the default path the automated chain uses. Fixed: push derives the identical default (one date read at the CLI boundary, R19). META-FINDING ON MY OWN TEST: the first version of the parity test compared through plan_pages with an explicitly passed roll_year and PASSED VACUOUSLY on the buggy code (the plan was correct, main()'s was not) - rewritten to drive push_wp.main itself, plus a fixture guard asserting the two candidate windows genuinely differ (else even the main()-level check passes by construction). The guard immediately caught a second vacuity (fin 2021-06 was recent under BOTH 2016 and 2026 windows) - dates moved to 2018/2019. Both reverted-sandbox FAILs recorded before the shipped versions went green (same lesson class as plan 1's R3-1b: a canary is worthless until measured failing on the code it claims to catch).
- [x] audit: S2-B Low - validate_mapping accepted source: dataset on markers/replace entries and silently ignored it (the check sat in the split branch). Fixed: refused, naming the mode ('source' is a split control). Failed first (probe: "accepted silently (BUG)").
- [x] audit: S2-C trivia - a malformed --today was validated only when a dataset entry read it; --today on a cv-only push was accepted unused. Fixed: derive_roll_year is called for its shape wherever --today appears, before the dataset decision. Failed first (argparse exit 2, refusal text unproven).
- [x] audit: S3-A (Low) - round-3 re-read of round-2's fix: derive_roll_year promised "YYYY-MM-DD" but checked only the DIGITS SHAPE: "2026-13-99" and "20261221" passed. Harmless to output (the year is all it uses - no wrong number can result) but a nonsense date must refuse (R8) once, in the shared rule (both CLIs together - S1-B's whole point). Fixed with a real-calendar check (datetime.date construction); 2024-02-29 accepted, 2026-02-30 refused. Failed first in the revert sandbox (1 FAIL, then OK restored).

## plan3.md
- [x] 1. Consent signal (non-blocking - decision 1) - dataset.consent_signal: published phq records whose RECORDED consent block is incomplete (given true + ISO date + non-empty source, judged as recorded - never rewritten, never invented) list their ids in BOTH CLIs' reports ("consent_signal" key) and stderr; withheld records never appear (publish is the owner's gate); a provided-complete block clears the signal; no message asserts absence (phrasing banned-word test). 12 tests.
- [x] 2. Anti-leak scan in preview/dry-run/apply - dataset.scan wired after the gate, before any client is built, in both CLIs (D6 position): a canary withheld value planted in a public field is refused (exit 2) with ZERO HTTP calls (FakeClient gets/puts assert empty), named by id:field + location, value never in stdout/stderr/JSON (F9c). Exemptions reported in the JSON ("scan": {leaks, exempt}). Two gaps closed by R35 round 1 (see S1-D, S1-E below): preview's scanned-text set now mirrors push's plan (every planned block, both label formats byte-identical); a leaked value in a CV-sourced block of a mixed mapping is caught by BOTH entrypoints.
- [x] 3. Drift detection + state.json (anomaly -> stop and ask - decision 3) - dataset.load_state/save_state/block_hash (normalized sha256, CRLF+strip - a line-ending never reads as a hand edit); push --apply in update mode reads dataset/state.json (absent -> "no_baseline" + the seeding-proof note; corrupt -> ERREUR exit 1, named, no request - found fail-first this round), compares EVERY baselined marker block BEFORE the write, refuses status "drift" (exit 2, unified diff to stderr only - live page content never rides the JSON report, zero PUT); --accept-drift requires --yes, proceeds over the existing pre-write backup (which holds the hand edit), and re-baselines from VERIFIED content - including the accepted-drift-on-an-unchanged-page case (R35 S1-A: without it every later --apply refused again over an already-accepted state). state.json advances ONLY for pages this run verified ("updated"/"unchanged" read-back); a failed read-back or a drift refusal leaves it byte-identical (pinned). Migration path: state never read or written, report shape gains no keys (pinned both directions). 13 tests.
- [x] 4. Seeding + equivalence diff - seed_dataset.py: dataset/<type>.yaml from cihr.json + the *_extra.yaml files merged in AT SEED TIME (the dataset becomes the single source; phq never seeded, D2 - --include-phq accepted only to be refused), deterministic slug ids (collision -> -2/-3, cross-file reuse refused), unknown/decorator fields dropped by the schema keep-set, --dry-run/--yes/--check/--json, overwrite refusal without --yes, foreign type file refusal even with --yes (pinned), writes contained to --data-dir (R24), never pushes. Equivalence: seeded-render vs cv-render per marker, LOCAL and offline (the fetch-vs-live variant would be a network test); the diff names records BY ID via a dual title->id authority (on-disk records + the recomputed seed map - R35 S1-B: the disk-only map misattributed a deleted record to its innocent sibling; fail-first measured on the revert sandbox); clean on the shipped fixture, tamper->differs(exit 1), and every report row carries values nowhere. The refusal text's promised name seed_dataset.py ships with both "seed"-pinning tests green. 17 tests.
- [x] 5. Automated push procedure documented in SKILL.md - seed -> equivalence proof -> owner's single go for the seeding push (one-time gate, not a per-update approval) -> no_baseline -> baseline established after verified read-back -> fully automated update_entry/preview/push chain with the after-the-fact report; the three stop-and-ask anomalies listed with their exact spellings (diff beyond entry+rolls / drift / anti-leak hit); Known limitations gained the hand-edit-stops-push line.
- [x] 6. Doc task + inventory + licence headers (R33/R23/R40) - manual 06: the "later plans" future tense removed (update mode ships), stage table + files list + suite list updated; script-inventory.md: seed_dataset.py prose entry, push/preview/dataset plan-3 prose, test line counts updated + test_seed_dataset line ADDED (script_inventory_check --check was FALSE at intake - the previous session created the file without its line; now TRUE); licence headers --check ok=1058 excluded=1 unchanged. README untouched (plan 5's).
- [x] 7. Security gate (R35), bounds 3/600000/2 re-init'd on this branch - round 1: 6 findings (S1-A/B/D/E/F code + S1-C test-hygiene meta; 3 Medium, 2 Low, 1 test-class), every CODE finding fixed with fail-first evidence on a byte-accurate revert sandbox; round 2 (read-only adversarial re-review of the round-1 fixes + a mutation sweep of the whole plan-3 delta): ZERO findings - closed at tick 2 (ticks 6,0; falling, no plateau). Full skill suite 391 green; no test does network I/O (FakeClient everywhere; seeding equivalence is render-vs-render); migration behaviour unchanged on existing fixtures (byte-identical reports, no state I/O, no scan).
- [x] audit: S1-A Medium (fail-first, revert sandbox) - accepted drift on a page with NOTHING to write never re-baselined (block_hash was computed only when state is None): every later --apply refused again over the state the owner had already accepted - an unwedgeable stop-and-ask loop. Fixed: the accepted-drift unchanged path computes read-back hashes from the live content and returns them; pinned by the follow-up run seeing "baselined".
- [x] audit: S1-B Medium (fail-first) - _differing_ids mapped titles only from the dataset ON DISK, so a record DELETED after seeding (the class of drift the D-U7 proof exists to catch) fell to the widen-honestly branch and blamed an innocent sibling (probe: comite-du-cv accused for comite-des-extras's absence). Fixed: merge a second title->id authority - the recomputed seed map (D-U1: same input -> same slug -> same id) - so the vanished record is named; the honest widen keeps meaning "genuinely unattributable".
- [x] audit: S1-C Low (test-hygiene, same class as plan 1's R3-1b/plan 2's S2-A) - the first fail-first run of the seed test was VACUOUS (tempfile under a dir inside Temp was caught by the repo-containment path via parents[4]; the sandbox had to sit at a mirrored depth) - fixed by relocating the sandbox, and the misattribution was then proven to fail on the pre-fix code.
- [x] audit: S1-D Medium (fail-first) - preview's anti-leak scan texts were built PER ENTRY inside the loop (only the LAST dataset entry's blocks reached dataset.scan): a withheld value planted in the FIRST entry passed preview (exit 0) while push refused (exit 2) - the S2-A divergence class, this time found by driving both entrypoints on a two-dataset-entry mapping with a plant on each side + a clean fixture guard (both pass: the refusal is the plant, not an artifact). Fixed: scan the accumulated set; the location keys now mirror plan_pages exactly ("%s [%s:recent]").
- [x] audit: S1-E Low (fail-first) - same root cause, one facet deeper: preview scanned ONLY dataset-sourced renders while push scans every planned block INCLUDING cv-sourced and markers/replace ones; a withheld value riding a cv block of a legal mixed mapping diverged the two checks (safe direction, but the acceptance names them one check). Fixed: preview collects scan texts for every block it renders (same render path, same labels); a same-row pin (identical FUITE/REFUS lines from both CLIs) was attempted and REJECTED as constructionally vacuous on clean fixtures - the cross-CLI line equality rides inside S1-D's test instead (real disagreement observed there).
- [x] audit: S1-F (found as an ERROR, fixed fail-first) - dataset.load_state raised WpSyncError uncaught out of push_wp.main when state.json is corrupt (the read sits after main()'s try/except closed): traceback instead of the contract's named ERREUR exit 1, and a JSON-capable operator saw nothing parseable. Fixed with a named refusal at the CLI boundary, BEFORE any page request; the migration path's blindness to the same corrupt file pinned separately.
- [x] audit trail: intake state reconstructed before touching code (git status + grep + suite run + ledger comparison - the previous session left tasks 1-5 coded, docs partially written, task 6's inventory line MISSING (script_inventory_check --check was FALSE at intake), tasks 6-7 unticked). Mutation sweep of the whole plan-3 delta (marker-asymmetry on consent, drift-check skip paths, state-write-on-failure, seed overwrite, location-key drift needle-side) came back clean; the three tests added by R35 round 2 were measured failing on byte-accurate revert sandboxes of their exact hunks and green on shipped code.

## plan4.md
- [x] 1. Formatted snapshot of live blocks, local, DOM-equivalence (no spike site - decision 5)
- [x] 2. Guardrail in SKILL.md (skill-local - decision 4, no R42, no editorconfig)
- [x] 3. html_format.py + tests
- [x] 4. Wire into render_entry + formatting_only preview flag
- [x] 5. Reformat rollout, one page at a time, backup + read-back as measurement (documented + rehearsed local, decision 5: the live rollout is the operator's, never a coding session's)
- [x] 6. Doc task + inventory + licence headers
- [x] 7. Security gate (R35), bounds 3/400000/2, ticks 3,0,0

Task-by-task evidence (plan 4, closed 2026-12-22, cloud-executed under the effort's R39 derogation):

- [x] 1. `html_format.py` + tests - the formatter parses to a token tree keeping EVERY tag's attribute bytes and every entity spelling RAW (never unescaped - R35 task 7: an escaped canary stays byte-identical, three tests: entity spellings, tag counts, an inert `&lt;script&gt;`), re-emits one entry per line (rows/items/paragraphs/headings/comments on their own lines), 2-space nesting secondary, inline `strong/em/a/br` never split, attributes sorted BY NAME with raw slices byte-verbatim, `<br/>` re-emitted `<br/>` (R35 round 2: the self-close slash is syntax, not whitespace), U+00A0 and friends are CHARACTERS (the collapse/strip classes are the HTML five ` \t\r\n\f`, never Python-generic `\s` - round-3 finding: `\s` ate French nbsp spacing), no trailing whitespace, final newline. Deterministic, idempotent (proved per fixture both profiles), a 201-gap brute-force MUTATION SWEEP (insert `\n` at every gap of a realistic multi-element block; every accepted mutant must re-format equivalently AND idempotently) pins the FORMATTER-REDUCER AGREEMENT invariant - the sweep found the real edge-whitespace asymmetry (formatter stripped block-edge run spaces, the classifier's reducer kept them). Equivalence is the token-REDUCTION comparison (whitespace-only text runs at block boundaries - render-invisible line-wrap points - drop out; between INLINE siblings the space survives: the D12 `</strong> <a` separator removal is NOT formatting-only, pinned both ways), plus an independent `dom_view` (visible text per block + every href) check - parsed, never whole-string-compared. `format_html(html, profile)`/`is_formatting_only(a,b)` (never raises: unparsed, empty or one token apart -> False) `+ dom_view` + profiles `wordpress`/`generic`/`raw` (identity) as plan4.md's Interfaces name them; unknown profile refuses naming the closed set; malformed HTML (unclosed tag/comment, mismatched close, unterminated or stray quote, `<pre>`, text/inline after a block sibling) refuses BY NAME (HtmlFormatError extends WpRefusal -> exit 2 contract), never a best-effort rewrite (the attribute scanner was rewritten strict after the first test run CAUGHT the old regex scrambling `<a href="x>y</a>` - fail-first observed). 42 tests, `Test/test_html_format.py` (R20 failure paths per class).
- [x] 2. Guardrail section in SKILL.md - the "Readable generated HTML" bullet, skill-local by owner decision 4 (worded: this skill's exception, no R42, no .editorconfig change), separation primary / 2-space nesting secondary verbatim from the plan; the drift-guardrail bullet now names the classification exception; instruction_budget --check exit 0 (70 273 chars, unchanged files).
- [x] 3. Formatted snapshot, LOCAL only - every block type (financement, implications, services, distinctions, phq tables) rendered from the update-mode pipeline, condensed-vs-formatted, each with DOM-equivalent + idempotent + parsed-text/links-identical measured True, shown in chat (2026-12-22). NO live fetch ran: no WP credentials exist in this environment (verified: WP_APP_USER/PASSWORD unset, no cookies.json found) - and task 3's "current published block" for an un-pushed researcher IS the renderable block; the live-site read-back measurement belongs to task 5's operator rollout per decision 5. The snapshot script lives in session temp (throwaway evidence); the DURABLE version of this proof is the test suite (task 1) itself.
- [x] 4. Wired at the single exit, both modes - `render.render_entry` gains `format_profile=None`; every block pair leaves through ONE `_format_exit` helper (the phq early-return re-pathed THROUGH it - the R27 header states the seam), default profile from config (html.default_profile = wordpress, provenance per R0/R4: no literal in code). `markers`/`replace` blocks (wp_common.render_block) are a STATED gap in SKILL.md's Known limitations (their blocks are key-dumps, the seam named by the plan is render_entry; is_formatting_only still keeps their drift check honest). preview.py: the D-U8.4 `formatting_only` report map hangs on the SAME `scanned` keys (S1-D/E accumulation untouched - the scan still sees exactly the pre-plan-4 text set), computed by re-rendering the block pair through the `raw` identity profile (the ONLY way to reach condensed bytes, one re-render per split entry, local) - true for every block of a formatted run (test pins the whole map all-True). THE DESIGN CALL (memory.md's pinned one), made in push_wp._process_page's code comment: the drift gate CLASSIFIES at the hash miss, never weakens - `normalize_block(live) != normalize_block(planned)` AND `is_formatting_only(live, planned)` -> a reformat (block report `formatting_only: true`, page result `reformats` rows marker/label-only (F9c), stderr line shown, baseline migrates on the EXISTING verified read-back path - no new write logic); any token difference, an unparseable side, an EMPTY live block (the wipe-by-hand hole, closed), or the plan-3 stale-hash-but-content-equal case (the normalization guard keeps accept-drift-on-unchanged as REFUSAL-not-classification) -> the untouched plan-3 drift refusal. TestDriftClassification drives the FULL CLI and pins BOTH directions with fixture guards making the cases observably different at the classifier itself (True for the pair the wedge test uses, False for the hand-edit pair - the plans-1-3 vacuity lesson), the untouched-page no-wedge case separately (plain first reformat = hash hit = ordinary write). Blast radius as predicted: test_dataset_mode (40) and test_seed_dataset (17) moved ZERO (render-to-render compares format both sides); test_render (36), test_verify_titles, migration suites moved ZERO; STATED DEVIATIONS: test_push_wp's two drift-hand-edit fixtures' needles embedded condensed whitespace (the formatted block gained a final newline -> the marker seam line pattern shifted) - needle updated WITH the fix at both sites (test_hand_edited_block_refuses_with_diff_zero_put, test_accept_drift_pushes_and_backup_holds_the_hand_edit), the tests' meaning (a real hand edit) unchanged, 83 count unchanged.
- [x] 5. Rollout DOCUMENTED + local rehearsal - SKILL.md's "Reformat rollout (D-U8.3, owner decision 5)" section: operator procedure, ONE page at a time, owner present at the first, dry-run -> push (--apply --yes) -> backup is the rollback -> the read-back IS the measurement -> diff backup-vs-read-back recorded DATED in the guardrail's Measurement log (R13, "no live-site reformat measured yet as of 2026-12-22" the current entry), next page only after; a drift refusal AFTER the classification means a REAL hand edit - read the diff with the owner. NO push ran in this session (decision 5 honored: rehearsal is the CLI-level TestDriftClassification suite, which is exactly this procedure against a FakeClient, first-reformat-push included).
- [x] 6. Docs (R33) + inventory (R23) + headers (R40) - manual 06: html_format.py line added, reformat-rollout sentence; script-inventory.md: html_format.py prose (the design call recorded there), push_wp/preview plan-4 deltas, suite count fourteen->fifteen, test_html_format.py named - script_inventory_check --check ends TRUE; licence headers --check ok both new files; SKILL.md Layout/Exit codes consistent.
- [x] 7. Security gate (R35) - bounds RE-INIT'D per-BRANCH from plan4.md's header (3/400000/2; state file records the reset). ROUND 1: 3 findings, all fixed with fail-first sandboxes at the MIRRORED DEPTH (rule 5): P4-R1-1 the flush-line edge whitespace broke the no-trailing-whitespace rule AND idempotence (formatter/reducer agreed only after both strip block-edge runs - fix in BOTH halves, sweep proves the agreement); P4-R1-2 the old attribute regex scrambled an unterminated quote best-effort (strict scanner, named refusal - a task-1 acceptance violated by my own first implementation); P4-R1-3 the classification was invisible in the human report (stderr `reformat [marker]` line, ids only, + test). ROUND 2 (adversarial re-read of the round-1 fixes + full delta): 1 finding fixed IN round 2's re-read (the <br/> slash-drop byte change - self_closed preserved, fail-first measured on a hunk-accurate revert: exactly its 1 test fails) -> recorded under round 2 (tick 0 means the ROUND ended finding nothing UNFIXED). ROUND 3 (targeted: the nbsp-vs-\s class decision, seams re-check, migration purity re-check: classification keys cannot appear without state, plan_pages/scan text set untouched): zero findings. TICKS: 3, 0, 0 - closed inside bounds at a no-finding round (R35 as amended: "a round with no finding" stops it; max_rounds 3 reached exactly as the ceiling). Evidence: single-file reverts of render/preview/push_wp each fail EXACTLY their seam's tests (10/1/2 of 42, rest green) on mirrored-depth sandboxes; the <br/> and nbsp hunks fail exactly their 1 test; shipped-code full suite: 433/433 green (42 new; the old 391 untouched in count, the two needles stated).
- [x] audit trail: intake re-verified the handoff seams before coding (render_entry exit shape, scanned-keys accumulation, block_hash normalization, state advance paths, the migration byte-freeze seams) against the code, not the plan text; the design call was made explicit in push_wp's comment + this ledger + SKILL.md BEFORE wiring, per memory.md; a live-site fetch was attempted only in the sense of CHECKING credentials (none exist here, reported) - zero network calls made, zero live writes, this worktree untouched by git.

## plan5.md
- [x] 1. Agent update flow (automated chain - decision 3)
- [x] 2. /portfolio update command
- [x] 3. SKILL.md consolidation
- [x] 4. Manual + README + CHANGELOG + mirrors
- [x] 5. End-to-end rehearsal LOCAL, fictitious data, mocked WordPress (decision 6)
- [x] 6. Security gate (R35), bounds 2/300000/1 + full offline suite + run-all-checks,
      then branch + linked Issue + PR (owner merges)

Task-by-task evidence (plan 5, closed 2026-12-22 across two sessions: the cut session
shipped tasks 1-5 and round 1 of the gate; the handoff session ran task 6's end-of-effort
run and wrote this section):

- [x] 1. `wp-portfolio-agent.md`: the "Update mode - the recurring single-record chain"
  section (U-Step 0 preflight through U-Step 4 report-after-the-fact + the update exit
  checklist) implements plan5.md's four-step flow verbatim: resolve-with-one-grouped-question
  / never-invent, confidentiality from the input with NO condition question (decision 1's
  consent discipline: never asks, never invents, never asserts missing), the internal chain
  with no pause (`update_entry.py` -> preview --today -> push dry-run -> push --apply --yes
  -> read-back -> public check), the three stop-and-ask anomalies named (diff beyond
  entry+rolls / hand drift / anti-leak hit), report by id and field only, `--accept-drift`
  only on the owner's explicit instruction. Tool list unchanged (Read, Bash - dataset
  writes still go through `update_entry.py`).
- [x] 2. `/portfolio update <type> <description>` in `.claude/commands/portfolio.md`: routes
  to the agent's update section, states the seeded-dataset prerequisite (refuses otherwise,
  pointing at plan 3's seed procedure), the migration procedure untouched except a pointer
  line; mirrors (.github prompt, .opencode agent) regenerated at task 4, never hand-edited.
- [x] 3. SKILL.md consolidation: "Dataset (recurring update mode)" section as shipped truth
  (dataset layout + state.json semantics, the two fail-closed confidentiality controls,
  consent_signal as a signal, the scan's minimum-length exemption reported not silent,
  confidentiality counts in both reports), two modes side by side with D1/D2 restated per
  mode, the readable-HTML guardrail + operator rollout kept OUTSIDE the agent's automated
  chain (decision 5), Known limitations honest (markers/replace un-formatted, scan
  exemption, drift baseline).
- [x] 4. manual 04/05/06 + README + CHANGELOG + inventory: the README row now describes
  migrate-once + keep-current (`/portfolio update`), manual 06 gained the update-mode prose,
  stage-table rows and the rehearsal suite line, CHANGELOG's Unreleased carries the effort
  entry; `script_inventory_check --check` TRUE (the new plan-5 test file listed),
  instruction_budget exit 0, licence headers ok=1061, mirrors regenerated by
  `install.ps1 -Profile engineering`, `test_codex_mirror` green.
- [x] 5. End-to-end rehearsal (decision 6) - LOCAL, fictitious data, mocked WordPress:
  `Test/test_update_rehearsal.py`, 6 tests, zero network (FakeClient everywhere). Chain
  exercised end to end: seed (equivalence status asserted) -> `update_entry add` of all
  five types incl. one withheld record and one private nested field -> preview (all
  `formatting_only` True on the scanned keys, consent_signal names the unconsented student
  by id, rolls empty at TODAY0) -> push dry-run (zero PUT, all would-change) -> first
  --apply (no_baseline -> state.json written, 6 PUTs, all updated) -> second --apply
  (baselined, ZERO writes, all unchanged - the steady state plan 5's acceptance names) ->
  the roll year (--today 2027: exactly the cumul-bearing pages rewrite, the markers page
  stays) -> the hand-edit drift anomaly (exit 2, one drifted page named, zero PUT, diff
  never rides the JSON, --accept-drift deliberately NOT used). F9c sweep over EVERY
  artifact the run produced - stdout/stderr, page bodies, request payloads, backups,
  state.json - for all four withheld strings, pinned as its own headline test. The
  markers/replace condensed gap re-asserted as EXPECTED behaviour (plan 4's stated
  limitation), not chased. BEHAVIOUR DISCOVERY (recorded per the handoff): the rehearsal's
  first expectation was wrong - at the roll year the moved WINDOW CAPTION rewrites every
  cumul-bearing dataset page (101/102/106), not only the rolling record's page; the pages
  without a window line (103/104) and the markers page (107) stay unchanged. This IS the
  entry-and-its-age-rolls diff decision 3 permits; the expectation was corrected to the
  real (correct) behaviour and the comment records it. New CODE shipped by plan 5 (the
  prose-plan exception, stated here): `dataset.confidentiality_counts` + the
  `confidentiality` report key in preview.py and push_wp.py - agent step 4's
  withheld-records/private-fields COUNTS (numbers only; the migration report stays
  keyless, pinned by `test_migration_report_shape_stays_frozen`). Fail-first evidence
  (cut session, recorded here): the TestConfidentialityCounts set measured RED on the
  pre-plan-5 code (AttributeError: no `confidentiality_counts`; KeyError: no
  `confidentiality` key) before the counts shipped; the 10 definitions_generic
  contract tests (suite 8 -> 18) measured red (9 shown failing at the cut) before the
  agent/command rewrite aligned the shared definitions with the shipped update surface.
  Rehearsal + counts re-verified green standalone by the handoff session before task 6.
- [x] 6. Security gate (R35) + the end-of-effort run. Bounds re-init'd per-BRANCH from
  plan5.md's header (2/300000/1; the state file shows the reset over plan 4's 3,0,0).
  ROUND 1 (cut session): TICKED findings=0, VERIFIED in `loop_bounds.py --json status`
  (branch feat/wp-portfolio-update-mode, one tick, 0) - the stop condition (a round with
  no finding) met; no round 2 owed, no tick added by the handoff session. TICKS: 0
  (one round, zero findings, closed inside bounds).
- [x] 6b. The FULL repository offline suite + `run-all-checks.ps1`, ONCE (rule 3):
  281 suites discovered, 281 passed, 0 failed, 0 not_run (775 s, 18 jobs,
  main-repo-venv interpreter); ALL 19 checks exit 0 (`All 19 check(s) passed`, wall
  969.7 s); `.rt-green.json` REWRITTEN (generated 2026-12-21T23:27:50, 571 code-file
  hashes) - the on-disk plan-1-era stamp is superseded, closing rule 3's wait. Known
  watch item CONFIRMED EXACTLY as the ledger carried it since plan 2:
  `test_loop_bounds.py` share #1 failed first-run under heavy parallel load (ERROR
  `test_cli_dry_run_writes_nothing_and_a_real_init_writes`), PASSED on the solo rerun,
  recorded flaky in the stamp - not caused by this effort (the effort only CALLS
  loop_bounds), not investigated further per the handoff. One earlier launch of the end
  run was lost to a harness server-restart interruption mid-fan-out (partial log showed
  only [PASS] lines; the stamp untouched); it was simply rerun, and the rerun is the
  green record above.
- [x] Effort census at plan 5's close: per-file, green - push_wp 83, dataset 50,
  html_format 42, dataset_mode 40, wp_common 39, render 36, update_entry 27,
  discover_preview 21, verify_titles 20, definitions_generic 18, cihr_cv 19,
  seed_dataset 17, parse_cv 12, wp_paths 10, wp_config 9, update_rehearsal 6 (new).
  TOTAL 449 across 16 suites (433 + the 10 contract tests + the 6 rehearsal tests;
  every pre-plan-5 count otherwise unmoved).
- [x] audit trail: the handoff session re-verified the cut session's claims before
  recording them (rehearsal file exists and runs standalone, 449/16 per-file census
  reproduced by running every suite by path, the R35 status read from the state file, the
  doc surface re-read against shipped behaviour for the acceptance's truth test); intake
  git facts read WITHOUT state change (`git status --porcelain`, branch, HEAD, diff-stat)
  for the delivery package - `delivery-package.md` in this folder carries the Issue body,
  the PR text (including the co-author convention: the owner credits the model per repo
  practice), and the 34-entry file manifest. NO git was run by this effort: the owner
  commits, opens the linked Issue (R30) and the PR on branch feat/wp-portfolio-update-mode,
  reviews and merges.

## Handoff to plan 3 (what plan 2 actually ships, 2026-12-22)

SESSION RULES (owner, 2026-12-22; full text in `memory.md`, which is GITIGNORED via
`docs/superpowers/` - this ledger keeps the compact copy so a worktree clean cannot lose
them): (1) each plan runs in a NEW chat session - a session never starts a plan after
carrying another; (2) when a plan closes, update `memory.md` for the next plan before the
session ends; (3) the FULL repository offline suite runs ONCE at the END of the effort
(plan 5's task 6), never between plans; (4) during a plan, run only the skill's own
suites (here the Test/ folder of wp-portfolio-sync) plus whatever suite the plan
explicitly touches. Plan 2 predates the rules' wording and honored them in substance
(closed on its 335 skill tests; its one full-suite launch was cancelled when rule 3
arrived; `.rt-green.json` on disk is plan 1's, to be rewritten by plan 5's end run).
Canonical ledger is THIS file (decision-level one-screen summary for the next session:
`memory.md` beside it). The repository-root `PROGRESS.md` in this worktree is stale
(its content belongs to the rt-observe journal-durable effort) - do not read it for this one.

Seams plan 3 builds on, already in the worktree:
- `push_wp.main` now loads the dataset itself when any split entry declares
  `source: dataset` (`data["_datasets"]`), validates `--today` shape+reality, derives
  `roll_year` (flag year, else system date - same rule as preview via
  `render.derive_roll_year`), threads it through `plan_pages(..., roll_year=)` and
  `render.dataset_entry_settings`. The anti-leak scan (task 2) belongs right after the
  gate call `verify_mapping` and before the client is built - the same before-any-network
  position D6 pins; the existing refusal block that catches the missing-dataset
  `WpSyncError` (label by `exit_code_for`) is the pattern to reuse.
- The missing-dataset refusal MESSAGE says "run the seeding first (seed_dataset.py)" and
  `test_dataset_mode` pins the word "seed" appearing in the output (two tests, preview and
  push). `seed_dataset.py` (task 4) is therefore already referenced by name in shipped
  refusal text: keep that exact spelling or update the two assertions.
- `dataset.py`'s loader globs `*.yaml` only (verified 2026-12-22): the D-U1
  `<data-dir>/dataset/state.json` sits beside the type files invisible to
  `load_dataset` - reading/writing it is plan 3's (state duties belong beside the loader per
  plan 3's file list, `dataset.py` gains the read/write helpers). Write it ONLY after a
  verified push - `_process_page` returns status "updated" exactly when the read-back
  confirmed every block; a failed read-back must leave state.json untouched (plan 3 task 3
  pins this).
- Consent signal (task 1) plugs where `preview.main`/`push_wp.main` build their reports;
  phq dataset entries are fully live now (render, gate approval via
  `render.dataset_title_section("phq")` -> the student name, exclusions, `owner_name`
  required). `private_values`/`scan` from plan 1 is the scan interface;
  `require_no_leaks` exists for refuse-only callers, `scan()` for REPORTING callers
  (it returns exempt lists - plan 1's F9 doc says why).
- The D2 phq refusal now has TWO spellings (`validate_mapping` and `render_entry`), both
  tested; keep both honest when touching either.
- R35 bounds are per-BRANCH, not per-plan: `loop_bounds.py init --yes` resets the shared
  tick list (plan 2 re-init'd after plan 1 closed 4 rounds). Record the ticks in the
  ledger line, the state file will only ever hold the last plan's.
- Full-suite status: per the owner's session rules (2026-12-22, memory.md), the full
  offline suite runs ONCE at the END of the effort (plan 5), never between plans. Plan 2
  closed on its own skill suites only: 335 green (test_dataset_mode 40, test_update_entry
  27, migration suites untouched and green). The one full-suite launch this session made
  (before the rule) was cut at the runner's 600 s default and was CANCELLED after the
  rule was written, mid-run with no verdict; the lone observed [FAIL] there -
  `test_loop_bounds.py#1`, FIRST run under 18-way load, an item this effort only ever
  CALLS (the ticks), never modifies - is noted here so plan 5's end-of-effort full suite
  starts with eyes open, not as an open item of plan 2's. The .rt-green.json on disk
  predates plan 2 (plan 1's 2026-12-21 write); plan 5's run rewrites it - that is the
  gate that matters, per R38/the improvement protocol.
- Vacuity lesson to carry (plan 2's S2-A meta-finding, same class as plan 1's R3-1b):
  when a test claims two entrypoints AGREE (preview vs push - plan 3 lives on this), drive
  BOTH entrypoints and add a fixture guard proving the disagreement is observable. A test
  that compares the fix against itself passes on the broken code.

## Handoff to plan 4 (what plan 3 actually ships, 2026-12-22)

Plan 3 CLOSED: 391 skill tests green (14 suites: push_wp 83, seed_dataset 17 new,
dataset 50, dataset_mode 40, the migration suites untouched), R35 ticks 5,0 inside
bounds 3/600000/2 (re-init'd on the branch; round 2's adversarial re-read of round 1's
six fixes found zero), docs/inventory/headers true (script_inventory_check was FALSE at
intake - plan 2's session had died mid task 6 leaving seed_dataset.py and its tests
coded but unlisted; this session reconstructed the intake, closed the gap, found and
fixed six plan-3-seam findings, each with a measured byte-accurate-revert-sandbox
fail-first except where stated). Session rules unchanged (memory.md). Plans 2 and 3 are
UNCOMMITTED; plan 4 starts from this same dirty disk (the owner commits; this effort
never runs git). The full offline suite still waits for plan 5's end run.

Seams plan 4 builds on:
- `render.render_entry` is the SINGLE exit point of every rendered block (task 4 applies
  `html_format.format_block` there, BOTH modes, D-U8.2). Every consumer downstream of it
  (the scan's folded matching - whitespace-insensitive by design; the gate's
  title regexes - tolerant of whitespace; `block_inner`/marker regexes - DOTALL,
  whitespace-free marker lines untouched; `normalize_block`'s CRLF+strip) keeps working,
  BUT `dataset.block_hash` hashes the NORMALIZED block: a formatted block versus a
  baseline hashed from the old condensed render IS a drift hit. Plan 4's own task 4
  classifies that as `formatting_only: true` (D-U8.4) - the interaction with plan 3's
  drift REFUSAL is task 4/5's design call and must be made explicitly, not discovered
  on the live site (memory.md's Do-not keeps the reasoning).
- `preview.py` accumulates every rendered block in ONE `scanned` dict keyed
  "page_id [label:kind]" (identical to plan_pages' locations - S1-D/E); hang the
  formatting_only per-block verdict on those keys. Both entrypoints re-render through
  `render_entry`, so what the formatter emits is what preview classifies and push sends.
- Equivalence fixtures: `test_dataset_mode.py`'s byte-identical cv/dataset comparisons
  and `test_seed_dataset.py`'s render-vs-render diff move together through the formatter
  (both sides format). Exact-string assertions embedding hand-written HTML whitespace
  elsewhere may need updates WITH the fix - stated deviations, test by test.
- Task 5 (the rollout) is documentation + a LOCAL rehearsal only in this effort
  (decisions 5/6): page-by-page on the real site is an operator action, backup +
  read-back as the measurement, recorded dated in SKILL.md's guardrail section (R13).
- Consent/scan/drift report keys ride a dataset-sourced run only; the migration report
  shape is byte-frozen (acceptance of every plan).

## Handoff to plan 5 (what plan 4 actually ships, 2026-12-22)

Plan 4 CLOSED: 433 skill tests green across 15 suites (test_html_format 42 new; the other
14 counts unchanged - only two test_push_wp fixture needles edited WITH the formatter, a
stated deviation in the ledger), R35 ticks 3,0,0 inside the re-init'd branch bounds
3/400000/2. Plans 2, 3 AND 4 are UNCOMMITTED (the owner commits; this effort never runs
git). The full offline suite still waits for plan 5's end run (rule 3).

What plan 4 ships, precisely:
- `html_format.py`: format_html(html, profile) (wordpress/generic/raw), is_formatting_only
  (never raises), dom_view (text-per-block + hrefs, the proof reader). Attributes sorted by
  name with raw slices byte-verbatim; entities NEVER unescaped; `<br/>` survives as
  `<br/>`; U+00A0 is a character (whitespace handling is the HTML five, ` \\t\\r\\n\\f`,
  never Python's \\s - the nbsp trap test pins it); malformed input refuses BY NAME
  (HtmlFormatError, a WpRefusal: exit-2 contract) - the parser has no best-effort path.
  Config key html.default_profile (value wordpress, provenance).
- The formatter applies at render_entry's exit ONLY: split blocks are formatted in BOTH
  modes (migration's split pages change CONTENT bytes - the point of D-U8 - while the
  migration report SHAPE stays byte-frozen, test-verified); markers/replace blocks
  (wp_common.render_block) are NOT formatted - stated Known limitation in SKILL.md, a
  one-line-per-site follow-up, and is_formatting_only keeps their drift honesty anyway.
- preview's report gains `formatting_only` (dataset-run only) keyed on the same scanned
  locations ("page_id [label:kind]"); push's block reports gain `formatting_only` and page
  results gain `reformats` (marker/label rows, F9c) + the stderr reformat line. The drift
  gate CLASSIFIES at the hash miss (the design call, in the code + inventory + ledger):
  normalization-unequal AND parsed-equal -> reformat passes, writes, the verified read-back
  migrates the baseline; real edit / unparseable / empty-live / stale-hash-but-equal-
  content -> the untouched plan-3 refusal. TestDriftClassification drives the full CLI and
  pins both directions with classifier-level fixture guards.
- SKILL.md: the readable-HTML guardrail (skill-local - decision 4), the drift bullet's
  exception sentence, and the "Reformat rollout" OPERATOR PROCEDURE with the empty dated
  Measurement log (R13). NO live-site rollout has run yet - the operator executes it page
  by page with the owner present (decision 5); plan 5's docs must keep pointing at it as
  an operator action, never fold it into the agent's automated chain.
Seams plan 5 builds on:
- Suite census now (per-file, green): push_wp 83, html_format 42, dataset 50,
  dataset_mode 40, render 36, update_entry 27, discover_preview 21, verify_titles 20,
  seed_dataset 17, cihr_cv 19, wp_common 39, parse_cv 12, wp_paths 10, wp_config 9,
  definitions_generic 8. TOTAL 433 across 15 suites.
- plan 5's end-to-end rehearsal (fictitious data, mocked WP) should exercise the WHOLE
  chain seed -> update -> preview (formatting_only rows) -> push dry-run/apply on a
  fresh-state page and on a formatted page (the second push must show unchanged/no-write);
  the markers/replace gap is expected behaviour there, not a bug to chase.
- The R35 bounds are per-BRANCH again: plan 5 re-inits with its own header (2/300000/1);
  the shared state file keeps only the last plan's ticks (this one shows plan 4's 3,0,0).
- README/CHANGELOG/mirrors consolidation and the run-all-checks + .rt-green rewrite are
  plan 5's (the on-disk .rt-green still predates plan 2; the end run rewrites it).
- If plan 5's rehearsal surfaces a renderer whose output html_format refuses (a
  render-invisible construct), the fix belongs in the RENDERER or in html_format's
  allowance WITH a sweep-pinned equivalence test - never in bypassing _format_exit
  (render_entry's exit is the single seam; the raw profile exists ONLY for preview's
  baseline re-render).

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
