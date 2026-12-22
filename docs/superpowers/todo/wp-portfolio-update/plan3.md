---
executor: cloud
tier: large
bounds:
  max_rounds: 3
  max_tokens: 600000
  plateau: 2
---
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-20
-->

# Plan 3 — Push path: consent signal, drift, seeding

Goal: an update-mode push is as guarded as the migration push, run WITHOUT per-step
approval (owner decision 3, 2026-12-20): a NON-BLOCKING consent signal for students
(owner decision 1), the anti-leak scan wired into preview/dry-run/apply, drift detection
against hand edits, and a one-time seeding that proves equivalence with the published
site before the first push. Depends on plan1 and plan2.

READ FIRST: `memory.md` in this same folder (one screen: decisions not to re-litigate,
the shape of what exists, the open thread), then the "Handoff to plan 3" block of
`progress.md` - what
plan 2 ACTUALLY ships and where its seams sit (it differs from plan 2's plan text in
three spots: push loads the dataset itself, `--today` is shared with preview through one
derivation, and `seed_dataset.py` is already named in shipped refusal text with tests
pinning it). The repository-root `PROGRESS.md` in this worktree is a stale file of a
different effort - not this one.
Skill at each step: `superpowers:executing-plans`; tests first (R20).

Files (9):
- Create: `.claude/skills/wp-portfolio-sync/scripts/seed_dataset.py`
- Create: `.claude/skills/wp-portfolio-sync/scripts/Test/test_seed_dataset.py`
- Modify: `.claude/skills/wp-portfolio-sync/scripts/push_wp.py` (update-mode gates)
- Modify: `.claude/skills/wp-portfolio-sync/scripts/preview.py` (scan + drift report)
- Modify: `.claude/skills/wp-portfolio-sync/scripts/dataset.py` (state.json read/write)
- Modify: `.claude/skills/wp-portfolio-sync/scripts/Test/test_push_wp.py` (new cases)
- Modify: `.claude/skills/wp-portfolio-sync/SKILL.md`
- Modify: `docs/reference/script-inventory.md` (R23)
- Modify: `docs/manual/06-skills.md` (R33)

Interfaces:
- `consent_signal(dataset: dict) -> list[str]` — record ids of phq records with
  `publish: true` and no consent block carrying a provided `given: true`, ISO date and
  non-empty source. NON-BLOCKING (owner decision 1): the ids appear in the preview and
  push reports; the list never refuses a push, never withdraws a record, and no message
  asserts that consent is absent (the tool cannot know). A consent block provided is
  stored verbatim; the tool never invents one and never asks for one as a condition.
- `block_hash(html: str) -> str` and state file `<data-dir>/dataset/state.json`:
  `{marker: {hash, pushed_on}}`, written only after a verified push (read-back, existing
  guardrail), never on dry-run.
- Drift check in push planning: current WordPress block hash vs state; a mismatch is one
  of the three stop-and-ask anomalies (owner decision 3): the automated run halts before
  the write, shows the diff, and only the owner's explicit instruction in this
  conversation lets `--accept-drift --yes` proceed, on top of the existing pre-write
  backup. First push with no state file: reported as `no_baseline`; the seeding
  equivalence below is its proof, then the push establishes the baseline.
- `seed_dataset.py --data-dir <dir> --json` — builds `dataset/*.yaml` from `cihr.json`,
  the `*_extra.yaml` files and exclusions; refuses to overwrite an existing dataset
  without `--yes`; writes nothing outside `--data-dir` (R24); prints the equivalence diff
  (rendered seeded blocks vs blocks fetched read-only from WordPress) record by record.

Tasks:
- [x] 1. Consent signal + tests: phq publish without a consent block PUSHES and lists the
  id in the report; a provided block clears the signal; non-phq types unaffected; no
  message asserts absence and no message or report carries a record field value.
- [x] 2. Anti-leak scan wired into preview, dry-run and apply (all three, like the
  anti-fabrication gate D6). Test: canary private value planted in a public field of
  another record is caught before any network call (mock asserts zero HTTP).
- [x] 3. Drift detection + state file. Tests with mocked WordPress: unchanged block pushes;
  hand-edited block refuses; `--accept-drift --yes` pushes and the backup contains the
  hand edit; failed read-back leaves state.json untouched.
- [x] 4. Seeding + equivalence diff. Tests on fictitious fixtures: seeded dataset renders
  byte-identical blocks to the migration path; a deliberately altered record appears in
  the diff by id; overwrite refusal without `--yes`.
- [x] 5. Automated push procedure documented in SKILL.md: seed, equivalence diff, the
  owner's single go for the seeding push (the migration-grade gate that opens the
  recurring mode), baseline established, then fully automated single-entry updates with
  the after-the-fact report; the three anomalies that halt and ask.
- [x] 6. Doc task (R33) + inventory (R23) + licence headers (R40).
- [x] 7. Security gate (R35) with the confidentiality boundary as its explicit scope;
  zero findings to close.

Acceptance: new and touched suites green offline; no test performs network I/O; migration
mode push behaviour unchanged on existing fixtures.
