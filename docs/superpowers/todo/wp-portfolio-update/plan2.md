---
executor: cloud
tier: standard
bounds:
  max_rounds: 3
  max_tokens: 500000
  plateau: 2
---
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-20
-->

# Plan 2 — Update CLI, one entry type at a time

Goal: `update_entry.py` adds, updates, retires and (un)publishes a single record of a
single type in the dataset, with per-type validation; preview renders the dataset through
the existing renderers with a rolling window. Depends on plan1 interfaces. In update
mode preview and dry-run are INTERNAL checks, not approvals (owner decision 3,
2026-12-20); migration mode keeps its two approvals unchanged.
Skill at each step: `superpowers:executing-plans`; tests first (R20).

Files (9):
- Create: `.claude/skills/wp-portfolio-sync/scripts/update_entry.py`
- Create: `.claude/skills/wp-portfolio-sync/scripts/Test/test_update_entry.py`
- Modify: `.claude/skills/wp-portfolio-sync/scripts/render.py` (dataset adapter only)
- Modify: `.claude/skills/wp-portfolio-sync/scripts/preview.py` (`source: dataset`)
- Modify: `.claude/skills/wp-portfolio-sync/scripts/push_wp.py` (mapping validation:
  `source: dataset` accepted; `renderer: phq` with `source: cv` still refused, D2)
- Modify: `.claude/skills/wp-portfolio-sync/templates/mapping.example.yaml`
- Modify: `.claude/skills/wp-portfolio-sync/SKILL.md`
- Modify: `docs/reference/script-inventory.md` (R23)
- Modify: `docs/manual/06-skills.md` (R33)

Interfaces:
- CLI: `update_entry.py {add|update|retire|publish|unpublish} --type <type>
  --data-dir <dir> [--record <yaml-in-data-dir>] [--id <id>] [--dry-run] [--yes] --json`.
  Writes only `dataset/<type>.yaml`; `--dry-run` prints the resulting record diff and
  writes nothing (R16); JSON report beside human text (R17); exit codes 0/2/1 (R12). In
  update mode the CLI runs with no interactive approval: the caller chains write, preview,
  dry-run and push in one automated pass.
- `validate_record(record: dict, entry_type: str) -> list[str]` — schema-driven: required
  fields, date shapes, allowed statuses, `id` slug shape; empty list means valid; every
  message names the field, never a private value.
- `dataset_items(dataset: dict, entry_type: str) -> list[dict]` in `render.py` — adapts
  public projections to the item shape each existing renderer already consumes; renderers
  themselves unchanged.
- Preview in update mode takes `--today YYYY-MM-DD` (injected date, R19), derives the
  reference year, applies `recent_window` from mapping configuration (R0), expands the
  `{window}` placeholder in `recent_label`, and lists block changes caused by the roll separately from record changes, so the
  after-the-fact report can name them (owner decision 3).

Tasks:
- [ ] 1. `validate_record` per type. Tests: one valid fictitious record per type passes;
  missing required field, bad date, unknown status and unknown key each refused with the
  field named (R20).
- [ ] 2. `add` / `update` / `retire` / `publish` / `unpublish` on the dataset file only.
  Tests: add then load round-trips; duplicate id refused; update of unknown id refused;
  retire keeps the record with `publish: false` and a `retired:` date (history is data,
  deletion is a manual file edit); dry-run writes nothing (file hash unchanged).
- [ ] 3. Dataset adapter + preview `source: dataset`. Tests: a seeded fictitious dataset
  renders the same blocks as the equivalent `cihr.json` fixture through the same renderer;
  a `publish: false` record and a `private:` field are absent from preview text and JSON
  (canary from plan1); roll listing names a record crossing the window when `--today`
  advances one year.
- [ ] 4. Mapping validation: `source: dataset` accepted for every renderer including phq;
  `renderer: phq` with `source: cv` still refused (D2 regression test); mixed sources in
  one mapping allowed per entry.
- [ ] 5. Doc task (R33) + inventory (R23) + licence headers (R40).
- [ ] 6. Security gate (R35), zero findings to close.

Acceptance: new suite green; `test_render.py`, `test_discover_preview.py`,
`test_push_wp.py` green; migration-mode preview output byte-identical on existing fixtures.
