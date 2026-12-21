# wp-portfolio-sync — recurring update mode: spec
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-20
-->

Status: owner decisions recorded 2026-12-20 (final section). Baseline: ResearchTools `main` at
`bfe5d24d74d4262c871cae21663d78ffe8868651`, skill `.claude/skills/wp-portfolio-sync/`
(one-shot CIHR/CCV XML migration, D1; no student data, D2; ThesisTracker Phase 2 and
narrative-cv Phase 3 not shipped). This spec adds a **recurring update mode** beside the
migration mode. Nothing in the migration mode changes behaviour.

## Intent and why

After the one-shot migration there will be no new CV XML. The researcher gives one new
entry at a time — a grant, a student, an implication, a service/media item, a distinction —
and the entry is added to the WordPress portfolio through the same markers and renderers,
with the update-mode automation of owner decision 3 (internal checks, after-the-fact
report; migration mode keeps its approvals). At every update, items that have aged past the recent window move from the
recent block to the history block. Some data must stay local and never be published: the
user marks it, and the tool guarantees it cannot reach WordPress, a preview, a log or a
report. The same local dataset later feeds the 4-page narrative CV (Phase 3), so it is the
single source; WordPress is a filtered public view of it, never a second source.

## Goals

1. One entry point per entry type: add, update, retire, publish/unpublish a single record,
   then preview, push, verify — reusing the existing pipeline and gates, automated per owner
decision 3 (2026-12-20).
2. A local structured dataset in `--data-dir` (outside the public repository, as today)
   holding every record, public and confidential, with an explicit per-record and
   per-field publication decision made by the user.
3. A fail-closed confidentiality gate: anything the user marked not-to-publish is
   structurally unable to reach rendered HTML, and a scan proves it before every push.
4. The recent/history split rolls forward at every update (window from configuration,
   reference year from an injected date, R19), so ageing items migrate to history without
   a separate operation.
5. Generated HTML is human-readable in the WordPress editor, under a written ResearchTools
   rule, enforced by a deterministic formatter and tests — not by convention alone.
6. Student (PHQ) records become updatable in this mode only, under an explicit consent
   record, without weakening D2 for the migration mode.

## Non-goals

- No change to the one-shot migration semantics (D1), its CLI, or its refusals.
- No ThesisTracker wiring (Phase 2) and no narrative-CV generator (Phase 3); this spec only
  keeps the dataset able to feed both later.
- No new entry types beyond the five existing renderers (financement, phq, implications,
  services, distinctions with its two subkeys).
- No editing of hand-written content outside `cvsync` markers, ever (existing guardrail).
- No automatic publication in migration mode: its two approvals stay mandatory. Update mode
  runs automated per the owner's decision 3 (2026-12-20): preview and dry-run are internal
  checks, the push completes and reports after the fact, and only an anomaly reaches the owner.

## Anti-goals (failure even if it works)

- A confidential value appearing in HTML, a preview, a JSON report, a log line or an error
  message. One leak invalidates the feature.
- Two diverging sources: a record edited in WordPress by hand and silently overwritten, or
  a dataset that no longer matches the published blocks without the tool saying so.
- Readable-HTML formatting that changes what the page renders (paragraph injection,
  whitespace-sensitive inline spacing) or that WordPress rewrites on save, making every
  push a formatting diff.
- A generic "any entry" free-form record with no per-type schema: unvalidatable input is
  how fabricated or misplaced data gets published.

## Design decisions (owner decisions recorded 2026-12-20)

### D-U1. Dataset layout

`<data-dir>/dataset/<type>.yaml`, one file per entry type (`financement.yaml`, `phq.yaml`,
`implications.yaml`, `services.yaml`, `distinctions.yaml`), plus
`<data-dir>/dataset/state.json` written only by the push (last-pushed block hashes, last
push date). YAML because the existing extras are YAML and a human must be able to read and
correct the file. Each record carries a stable `id` (slug chosen at creation, never
reused), the type's public fields, and the two confidentiality controls of D-U2. Unknown
top-level keys are a refusal (exit 2), never ignored: a misspelled field must not silently
drop data, and a field the schema does not know must not silently become public.

### D-U2. Confidentiality model — user marks, tool enforces

Two controls, both explicit in the record, both fail-closed:

- `publish: false` — the whole record stays local. It is excluded from rendering, from
  public counts and cumuls, and from every report field except a bare count of withheld
  records. Default when absent: the type schema decides, and for `phq` the default is
  `false` (the owner sets `publish` per record; owner decision 1, 2026-12-20).
- `private:` — a nested mapping of fields the user does not want published (amounts,
  internal notes, a student's programme details, a funder's file number). Private keys are
  never read by a renderer: renderers receive a **public projection** of each record built
  by whitelist from the type schema, so a private field cannot leak through a renderer
  change. The whitelist is data (one schema table per type, R5/R6), not code scattered
  across renderers.

Enforcement, in depth:

1. Projection by whitelist (structural: private data is absent, not filtered out late).
2. Anti-leak scan before any network call, in preview, dry-run and apply alike: every
   string value under `private:` and every field of a `publish: false` record is
   normalised (case, accents, whitespace) and searched in the rendered HTML, the preview
   text and the JSON report. A hit is a refusal (exit 2) naming the record `id` and the
   field name — never the value. Short values below a configured minimum length are
   exempt from the scan (a year or "oui" would false-positive) but remain structurally
   withheld by the projection; the exemption list is reported, not silent (R8).
3. The existing `sensitive_keys.json` denylist keeps applying to `markers`/`replace`
   entries, unchanged.
4. Error messages, logs and the agent checklist never echo a private value (security.md:
   do not log raw user content). Tests pin this with a canary value.

### D-U3. Update operations, per type

One CLI, `scripts/update_entry.py`, subcommands `add`, `update`, `retire`, `publish`,
`unpublish`, each taking `--type`, `--data-dir`, `--json`, and the record fields as a YAML
file (`--record <path>`, contained in `--data-dir`, R24) or, for `update`, a partial record
merged by `id`. Per-type validation lives in the schema table: required fields, date
shapes, allowed statuses, the date field that drives the recent/history split (end date;
start date for services/media; ongoing = recent). The CLI writes only the dataset file;
publishing stays with `preview.py` / `push_wp.py`, extended to read the dataset when the
mapping entry declares `source: dataset`. One entry type per invocation: a mixed batch is
several invocations, so each change stays reviewable. In update mode the whole chain
(dataset write, preview, dry-run, push, read-back, report) runs with NO per-step approval
(owner decision 3, 2026-12-20): preview and dry-run are internal checks, the push completes
and reports after the fact (page link, record diff, items rolled to history). Only an
anomaly stops the run and asks the owner: a diff holding anything besides the entry and its
age rolls, hand drift on the page since the last push, or an anti-leak hit. The one
non-anomaly question allowed is a missing field that cannot be invented, asked once,
grouped.

### D-U4. Rolling window

In update mode the reference year is derived from an injected `--today` (default: the
system date, passed in by the caller, R19 — logic itself reads no clock). `recent_window`
stays configuration (6 for the owner; no literal in code, R0). `recent_label` becomes a
template with a `{window}` placeholder so the caption cannot go stale. Every preview in
update mode lists the records that change block (recent → history) because of the roll,
separately from the record the user just added.

### D-U5. Students (PHQ) and consent

D2 stands for migration: the XML supervision section is still never parsed, and a mapping
with `renderer: phq` and `source: cv` is still refused. In update mode, `publish` on a `phq`
record is the owner's decision alone (owner decision 1, 2026-12-20). A consent block
(`consent: {given: true, date: YYYY-MM-DD, source: <how consent was obtained>}`) is
recorded when provided and never fabricated: no date is invented, and the tool never
asserts that a record lacks consent, since it cannot know. Missing consent is at most a
signal: the report lists the affected record ids, never a refusal, a withdrawal or a
delay. `render_phq` is reused as-is; the dataset adapter supplies its item shape. Public
counts and the global numbering are computed from published records only, by the renderer,
never by hand.

### D-U6. Drift detection

`state.json` stores the hash of each marker block as last pushed. Before a push in update
mode, the current WordPress block is hashed and compared: a mismatch means a hand edit
inside the markers since the last push. The push refuses (exit 2) and shows the diff;
`--accept-drift` (with `--yes`) overwrites knowingly, and the overwritten block is in the
existing pre-write backup. This replaces the migration mode's "never re-run" rule with a
checked, explicit equivalent for recurring use.

### D-U7. Seeding the dataset

A one-time `scripts/seed_dataset.py` builds the dataset from the existing inputs
(`cihr.json`, the `*_extra.yaml` files, `historique/*.md` static blocks stay static) and
proves equivalence: rendering the seeded dataset must reproduce the currently published
blocks, or the diff is shown record by record; the owner's single one-time go before
the seeding push opens the recurring mode (this one-time gate is not a per-update approval). Seeding writes only inside `--data-dir`; it never pushes.

### D-U8. Readable generated HTML

Verified at the baseline commit: ResearchTools has general code-style rules
(`.claude/rules/code-style.md`, R0–R41) and an `.editorconfig`, but **no HTML-specific
readability rule**, and `.editorconfig` has no `[*.html]` section (HTML falls under the
default indent of 4). The generated blocks today are condensed: list items and table rows
are concatenated with no line breaks (`"".join(...)` in `render.py`), so the WordPress
editor shows near-unreadable walls of markup.

The fix is a skill-local guardrail plus a
mechanism, not a renderer rewrite (owner decision 4, 2026-12-20: this is an exception of
this skill, NOT a workspace rule — no R42 in `code-style.md`, no `.editorconfig` change):

1. Inside this skill, HTML written into WordPress is formatted, never condensed. FIRST and
   primary: EVERY entry occupies its own line or lines, separated from the others — one
   table row per student, one paragraph per grant with its internal lines, one list item
   per entry; titles and marker comments stand on their own lines; no concatenation of
   entries without a line break. SECONDARY: a 2-space indent per nesting level, always
   subordinated to the separation rule. Inline elements (`strong`, `em`, `a`, `br`) stay
   inline with their text; attributes in a fixed order; no trailing whitespace; final
   newline.
2. `scripts/html_format.py`: a deterministic, idempotent formatter applied to every
   rendered block at the single exit point (`render_entry`), in both modes. Renderers keep
   building strings as today; formatting is one tested function, not five renderer edits.
3. WordPress reality check, on the site itself (owner decision 5, 2026-12-20: no test
   site, no spike page): the first reformat push goes one page at a time, each page with
   the existing pre-write backup and the existing read-back after the write. The read-back
   IS the measurement of what WordPress rewrites; the backup is the rollback path. The
   measured outcome, dated and naming the method, is recorded in this skill's guardrail
   section (R13).
4. Formatting-only diffs are classified in preview (`formatting_only: true` per block when
   the parsed DOM text and every link are unchanged and only whitespace moved), so the
   reformat is provable before it pushes and later diffs stay meaningful.

## Language and conventions (R26)

Python, same version and environment as the existing skill (`.venv-skills`); type hints in
every signature; `snake_case` functions, `PascalCase` classes; R27 docstring headers on
every new function; tests in `.claude/skills/wp-portfolio-sync/scripts/Test/test_*.py`,
run per file with `python <file>` during a plan and the offline suite once after the last
plan (testing.md); every suite asserts a failure path (R20); fixtures fictitious (R34);
new scripts and test files get their script-inventory line (R23); every new file carries
the licence header (R40). Exit codes keep the existing contract: 0 success, 2 refusal by
design, 1 failure (R12). State-changing CLIs offer dry-run/`--yes` and `--json` (R16, R17).
No numeric literal for window, lengths or thresholds in code — configuration with
provenance (R0, R4). Plans state interfaces and tests, never literal code to transcribe
(R29). Each plan ends with its doc task (R33: SKILL.md, agent, command, manual chapter,
README feature list) and the R35 security gate as its last task.

## Owner decisions (recorded 2026-12-20)

1. Student consent (D-U5): never blocking. Recorded when provided, signalled by record id
   when missing, never refused, never withdrawn, never asserted absent. `publish` is the
   owner's per-record decision.
2. Bounds (R38), rounds / tokens / plateau, written in each plan header: plan1 3/400000/2,
   plan2 3/500000/2, plan3 3/600000/2, plan4 3/400000/2, plan5 2/300000/1.
3. Approvals: update mode fully automated with an after-the-fact report (link, diff, rolled
   items); preview and dry-run are internal checks; stop-and-ask only on the three
   anomalies; one grouped question for an uninventable missing field. Migration mode keeps
   its two approvals unchanged.
4. HTML readability: a skill-local exception of wp-portfolio-sync — no R42, no
   `.editorconfig` change; entry separation first, 2-space nesting indent second.
5. No spike, no test site: the reformat push runs page by page on the real site, pre-write
   backup and post-write read-back as measurement and rollback.
6. Delivery: branch + linked Issue + opened PR, the owner merges; the end-to-end rehearsal
   is local on fictitious data; the owner's first real entry is the live proof.
R39 derogation granted for this whole effort: the cloud session codes (owner's order,
2026-12-20).

## Plan map

- `plan1.md` — dataset and confidentiality core (D-U1, D-U2): schema table, projection,
  anti-leak scan, templates. No WordPress contact.
- `plan2.md` — update CLI per entry type (D-U3, D-U4): add/update/retire/publish,
  validation, rolling window, dataset adapter into the existing renderers, preview.
- `plan3.md` — push path (D-U5, D-U6, D-U7): consent signal (non-blocking), drift detection,
  seeding with equivalence proof, the automated update-mode push procedure.
- `plan4.md` — readable HTML (D-U8): formatter at the render exit, formatting-only diff
  classification, the page-by-page reformat push whose read-back measures WordPress.
- `plan5.md` — agent, command and documentation: the automated `wp-portfolio-agent` update
  flow, `/portfolio update`, SKILL.md, manual, mirrors, final security gate.

Order: plan1 → plan2 → plan3; plan4 is independent of plan2/plan3 and may run after plan1;
plan5 last. Each plan is one executor run (R38) and names at most ten files (R26).
