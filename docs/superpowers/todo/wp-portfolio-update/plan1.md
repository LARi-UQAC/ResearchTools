---
executor: cloud
tier: standard
bounds:
  max_rounds: 3
  max_tokens: 400000
  plateau: 2
---
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-20
-->

# Plan 1 — Dataset and confidentiality core

Goal: the local dataset format, the per-type schema table, the public projection and the
anti-leak scan exist and are tested offline. No WordPress contact, no CLI yet.
Skill at each step: `superpowers:executing-plans`; tests first (R20); `code-review` and
`security-review` at the end (R35).

Files (8):
- Create: `.claude/skills/wp-portfolio-sync/scripts/dataset.py`
- Create: `.claude/skills/wp-portfolio-sync/scripts/dataset_schema.json`
- Create: `.claude/skills/wp-portfolio-sync/templates/dataset.example.yaml`
- Create: `.claude/skills/wp-portfolio-sync/scripts/Test/test_dataset.py`
- Modify: `.claude/skills/wp-portfolio-sync/SKILL.md` (dataset layout section)
- Modify: `docs/reference/script-inventory.md` (R23 lines)
- Modify: `docs/manual/06-skills.md` (R33)
- Modify: `README.md` (feature list, R33)

Interfaces produced (later plans consume exactly these):
- `load_dataset(data_dir: Path) -> dict[str, list[dict]]` — records per type; refuses
  (exit-2 exception type from `wp_errors.py`) on unknown type file, unknown top-level key,
  duplicate `id`, malformed YAML, path escaping `--data-dir` (R24).
- `public_projection(record: dict, entry_type: str) -> dict | None` — whitelist projection
  from `dataset_schema.json`; `None` when `publish: false`; never contains a `private:`
  key or value.
- `private_values(dataset: dict) -> list[PrivateValue]` — every withheld string with its
  record `id` and field name, for the scan; values themselves never logged.
- `scan_for_leaks(texts: dict[str, str], dataset: dict, min_length: int) -> list[Leak]` —
  normalised (case/accent/whitespace) search; a `Leak` carries record id, field name and
  which text matched, never the value; below-minimum values are returned as exempt, listed
  separately, not silently dropped (R8).
- Schema table per type: required fields, optional public fields, date field driving the
  recent/history split, allowed statuses, default `publish`. One table, data not code
  (R5, R6). Types: financement, phq, implications, services, distinctions (subkeys prix,
  contributions_cles as a record field).

Tasks:
- [ ] 1. Schema table + template. Fictitious records only (R34), one per type, showing
  `publish: false` and a `private:` block. Test: schema loads; every renderer item field
  used by `render.py` today is present in its type's public whitelist (guards drift between
  schema and renderers).
- [ ] 2. `load_dataset` with refusal paths. Tests: unknown key refused; duplicate id
  refused; a dataset path outside `--data-dir` refused; missing dataset directory is a
  named error, not an empty dataset (R3, R8).
- [ ] 3. `public_projection`. Tests: private fields absent; `publish: false` yields `None`;
  a phq record with `publish: true` and no consent block projects NORMALLY (owner decision
  1: consent never gates publication; the missing-consent signal is plan3; the projection
  stays fail-closed on `private:` and `publish` only).
- [ ] 4. `scan_for_leaks` with a canary private value. Tests: canary in HTML detected with
  id+field and no value in the result or in any exception message; accent/case variant
  detected; short value reported exempt; clean text passes. At least one failure path per
  suite (R20).
- [ ] 5. Doc task (R33) + inventory lines (R23) + licence headers (R40).
- [ ] 6. Security gate (R35): review the projection and scan as a confidentiality boundary;
  findings become `audit:` lines in `progress.md`; zero findings to close the plan.

Acceptance: `python .claude/skills/wp-portfolio-sync/scripts/Test/test_dataset.py` green;
existing suites of touched files green; no behaviour change to migration mode (its suites
unchanged and green).
