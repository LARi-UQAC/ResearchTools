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

# Plan 4 — Readable generated HTML (skill-local guardrail + formatter)

Goal: HTML written into WordPress is readable by a human in the editor, under a
skill-local guardrail of wp-portfolio-sync (owner decision 4, 2026-12-20: NOT a workspace
rule, no R42, no `.editorconfig` change), produced by one deterministic formatter, with
proof that formatting changes nothing rendered (same text, same links). The rollout pushes
ONE page at a time on the real site with the existing backup and read-back (owner decision
5): the read-back IS the WordPress measurement, the backup is the rollback. Independent of
plan2/plan3; run after plan1.
Skill at each step: `superpowers:executing-plans`; tests first (R20).

Files (7):
- Create: `.claude/skills/wp-portfolio-sync/scripts/html_format.py`
- Create: `.claude/skills/wp-portfolio-sync/scripts/Test/test_html_format.py`
- Modify: `.claude/skills/wp-portfolio-sync/scripts/render.py` (format at `render_entry`
  exit only)
- Modify: `.claude/skills/wp-portfolio-sync/scripts/preview.py` (formatting-only diff flag)
- Modify: `.claude/skills/wp-portfolio-sync/SKILL.md` (readable-HTML guardrail,
  skill-local; NO workspace rule, NO `.editorconfig` change)
- Modify: `docs/reference/script-inventory.md` (R23)

Skill-local guardrail (worded for SKILL.md; owner decisions 4 and 5, 2026-12-20):
every entry of generated HTML occupies its own line or lines, separated from the others
- one table row per student, one paragraph per grant with its internal lines, one list
item per entry; titles and marker comments stand on their own lines; no concatenation of
entries without a line break. Secondary, always subordinate to the separation: nested
elements indented 2 spaces per level; inline elements (strong, em, a, br) stay inline
with their text; attributes in a fixed order; no trailing whitespace; final newline.
What WordPress really does with the newlines is measured on the site by the page-by-page
reformat push itself (pre-write backup, read-back of content.raw), never on a test site,
and the dated outcome is recorded in this skill's guardrail (R13).

Interfaces:
- `format_html(html: str, profile: str) -> str` — deterministic and idempotent
  (`format_html(format_html(x)) == format_html(x)`); profiles `generic` and `wordpress`
  (the `wordpress` profile starts at the measured-safe policy - no blank lines inside a
  marker block - and is adjusted only from a dated read-back observation); unknown profile
  is a refusal (R8), never a silent default. The module belongs to this skill, not to the
  workspace.
- Preview report gains `formatting_only: bool` per block: true when the parsed DOM text
  and structure are unchanged, every link identical, and only whitespace moved.

Tasks:
- [ ] 1. `html_format.py` + tests: condensed list/table fixtures (shaped like today's
  `render.py` output) format to one entry per line, 2-space nesting secondary;
  idempotence; DOM-equivalence (same tags, attributes, text and links before/after,
  parsed, not string-compared); inline markup not split; malformed HTML is a named refusal,
  never a best-effort rewrite (R8); failure path per R20.
- [ ] 2. Guardrail section in SKILL.md as a named skill-local exception (no code-style
  rule, no `.editorconfig` change). Check: `instruction_budget.py --check` still passes.
- [ ] 3. Formatted snapshot of the live blocks, built LOCALLY and shown in chat: the
  current published block of each mapping entry, fetched read-only, run through
  `format_html`, each with a DOM-equivalence proof (same text, same links, only whitespace
  moved). No write yet. Optional on the owner's request: the formatter code shown in the
  chat viewer before any publication.
- [ ] 4. Wire into `render_entry` exit for both modes; existing renderer tests updated only
  where they assert condensed strings, each change reviewed as formatting-only. Test: a
  full fictitious preview shows readable blocks and `formatting_only: true` against the
  condensed baseline.
- [ ] 5. Reformat rollout on the real site (owner decision 5): ONE page at a time, pre-write
  backup (existing mechanism), push, read-back comparison of `content.raw` and of parsed
  text/links, recording exactly what WordPress rewrote; the dated outcome written into the
  SKILL.md guardrail (R13); only then the next page. Rollback = restore the backup. The
  owner is present at the first page.
- [ ] 6. Doc task (R33) + inventory (R23) + licence headers (R40).
- [ ] 7. Security gate (R35): formatter must not unescape entities or alter attribute
  values; test with an escaped canary. Zero findings to close.

Acceptance: new suite green; `test_render.py` green; every rollout page's read-back shows
text and links unchanged (formatting-only), recorded with its date in the SKILL.md
guardrail.
