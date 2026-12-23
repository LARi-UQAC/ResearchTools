---
name: wp-portfolio-sync
description: "Migrate a researcher's final CIHR / Canadian Common CV XML export into their WordPress portfolio once, through the WordPress REST API, between cvsync markers. Trigger on: WordPress portfolio, CV XML to WordPress, CCV migration, portfolio.uqac.ca, /portfolio, /portfolio update, portfolio dataset entry."
---
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-10-02
-->

# WordPress Portfolio Sync

Two modes share one pipeline (D1 and the dataset sections below): the **one-shot
migration** of a researcher's final CIHR / Canadian Common CV (CCV) XML
export - parsed, mapped to WordPress pages, previewed, and pushed through the WordPress
REST API between `<!-- cvsync:MARKER -->` comments. Once pushed, the website is the source
of truth for migrated data; the XML is never read again, and the migration is never re-run
over the same section. The **recurring update mode** keeps the researcher's own dataset
(YAML, one file per type) as the single source and pushes single-record changes through the
same markers, renderers and gates; the dataset section below documents it. The mode runs AUTOMATED (owner
decision 3, 2026-12-20): preview and dry-run are internal checks, the push completes, and
the after-the-fact report carries the page links, the record diff, the rolled ids, the
confidentiality counts, the drift status and the consent-signal ids - never a withheld
value. Scope by mode: D1 (the one-shot, website-the-source-of-truth rule and its two
approvals) governs the migration only; D2 (never publish supervision read from the XML)
governs both - update mode publishes only phq records the owner wrote into the dataset.

**No student data is parsed from the XML.** `cihr_cv.py` recognises no supervision section
at all. A mapping entry with `renderer: phq` and `source: cv` is refused everywhere this
skill checks a mapping (D2): the migration mode never publishes supervision. In the
recurring update mode a `phq` entry exists ONLY with `source: dataset` - records the owner
wrote themselves, `publish` decided per record (owner decision 1) - and ThesisTracker
(Phase 2) and narrative-cv (Phase 3) stay separate, later efforts whose wiring this skill
does not ship.

## Prerequisites

- `pip install -r scripts/requirements.txt` (PyYAML, `requests` - imported lazily, only when
  a network call is about to be made).
- WordPress credentials in the environment, never committed:
  - `WP_APP_USER` and `WP_APP_PASSWORD` - a WordPress Application Password, created once
    under *Users -> Profile -> Application passwords* while signed in.
  - Fallback: a cookie file (`config/cookies.json`, see
    `templates/cookies.json.example`), path from `WP_COOKIES` or `<data-dir>/config/cookies.json`
    - still contained to `--data-dir` the same as every other researcher-supplied path.
    Works, but expires with the session that produced it. A write (`push_wp.py`) additionally
    needs `WP_NONCE` set to the nonce a logged-in WordPress session returns; without it a
    cookie-authenticated push refuses up front rather than failing on every individual PUT.
    A read-only cookie session (`discover.py`, which never writes) does not need it.

## Data folder

All researcher data (the XML, `cihr.json`, `config/`) lives under an explicit `--data-dir`
given on every command, which must resolve outside this repository (the repository is
public). Layout:

```
<data-dir>/
  cv.xml                     input, supplied by the researcher
  cihr.json                  written by cihr_cv.py
  config/mapping.yaml        required
  config/pages.json          written by discover.py
  config/exclusions.yaml, implications_extra.yaml, services_extra.yaml,
    distinctions_extra.yaml, contributions.yaml, historique/*.md   all optional
  config/cookies.json        optional, fallback authentication, a secret
```

## mapping.yaml

See `templates/mapping.example.yaml` for a fully worked, fictitious example. Top level, all
required: `site` (https URL), `ref_year` (int), `recent_window` (int >= 1), `recent_label`
(string), `excluded_funding_statuses` (list, may be empty), `entries` (non-empty list). Each
entry has `cv_path`, `page_id`, `mode` (`markers` | `replace` | `split`), and mode-specific
keys - `marker` for `markers`; `renderer`, `recent_marker`, `history_marker` and (for
`distinctions`) `subkey` for `split`; nothing more for `replace`. A `split` entry may add
`source: dataset` (update mode, default `cv`); a `phq` dataset entry must also carry
`owner_name`. `validate_mapping` refuses
a missing key, a wrong type, `renderer: phq` without `source: dataset`, an unknown renderer
or source, a duplicate
`(page_id, marker)` pair, and a `replace` page shared with another entry.

## Dataset (recurring update mode)

The recurring update mode keeps every record - public and withheld - in
`<data-dir>/dataset/<type>.yaml` (one file per type: `financement.yaml`,
`phq.yaml`, `implications.yaml`, `services.yaml`, `distinctions.yaml`),
plus `<data-dir>/dataset/state.json`, the drift baseline written only by
a verified push or a verified unchanged apply (`block_hash`/`load_state`/
`save_state` in `dataset.py`): one `{hash, pushed_on}` per marker, hashes
and dates only, never block content. `state.json` is invisible to the
loader (which globs `*.yaml` only).
Each record carries a stable `id` (a slug, never reused across types), the type's public
fields, and two fail-closed confidentiality controls: `publish: false`
withholds the whole record, and `private:` marks fields (true for a whole
field, a nested mapping to hide selected keys of a mapping or list field),
alongside `retired:` and a `consent:` block recorded only when provided
(never blocking, never invented - owner decision 1, 2026-12-20). The push
and preview reports carry `consent_signal`: the ids of published `phq`
records whose recorded consent block is incomplete as recorded (given
true + ISO date + non-empty source). It is a SIGNAL: nothing refuses,
withdraws or asserts consent is absent (the tool cannot know), no line
carries a record field value, and `--apply` pushes anyway. Unknown
top-level keys are refused. The field whitelist lives in
`scripts/dataset_schema.json` (data, not code); a record is rendered only
through its public projection, and an anti-leak scan (`scripts/dataset.py`,
minimum length from `wp-sync-config.json`'s `leak_scan.min_string_length`, short values reported exempt rather than silently skipped, and a report referencing a withheld item through its `describe()` id:field form, never its value`)
runs in `preview.py` and `push_wp.py` (dry run and `--apply` alike) right
after the anti-fabrication gate and before any client is built - no HTTP
call happens behind a scan refusal. Preview renders first, buffers its
per-entry lines, and prints them only once the scan cleared: a snippet
carrying a withheld value never reaches the terminal. Beyond the
below-minimum exemption, a withheld value that a PUBLISHED record of the
same type carries at the same field path (the shared "comite"/"membre"
enum words, repeated dates) is exempt from the search and reported exempt
- a text search cannot attribute such a row, and the projection (depth 1)
is its confidentiality guarantee; distinctive values keep the full teeth.
The scan reads every block either CLI would send - dataset-sourced AND
cv-sourced blocks of a mixed mapping, in identical `page_id [label]`
locations - so preview and push refuse on the same rows or both pass
(one check, run three times; plan 2's S2-A lesson). The JSON report
carries `scan: {leaks, exempt}` as id:field strings and `confidentiality: {records,
fields}` - plan 5's counts of withheld records and private fields (numbers only: a count
discloses no id, no field name and no value, so it is safe where D-U2 bars anything else). Copy
`templates/dataset.example.yaml` into a type file to start.

Single-record updates go through `scripts/update_entry.py`:
`add|update|retire|publish|unpublish --type <type> --data-dir <dir>
[--record <yaml-in-data-dir>] [--id <id>] [--dry-run] [--yes] --json`.
It validates the record against the schema table (required fields, per-type/subkey
required fields, date shapes - loose month for renderer fields, strict quoted ISO for
`retired:`/`consent:` control dates, allowed statuses, `id` slug), then writes only the
type's dataset file. `update` merges a partial record by `id`; `retire` sets
`publish: false` plus a `retired: {on: "<YYYY-MM-DD>"}` date (history is data - deletion
stays a manual file edit); `--dry-run` prints the resulting record and writes nothing
(file byte-identical); a real write needs `--yes`. Refusals name the record `id` and the
field, never a value.

`preview.py` and `push_wp.py` read the dataset when a mapping entry declares
`source: dataset` (mixed sources in one mapping are allowed; the entry's `cv_path`
then keeps serving as its label). The dataset's records go to the renderers through the
same public projection, so a withheld record and a `private:` field are structurally
absent from what renders, what the anti-fabrication gate approves, and what pushes. In
update mode `preview.py` and `push_wp.py` both take `--today YYYY-MM-DD` (one shared
derivation - that date's year, else the system date's, R19 - so a dry run plans exactly
what the preview showed), derives the reference year, expands the
`{window}` placeholder of `recent_label` in `mapping.yaml`, and lists - separately, by
record `id` - the records that cross the recent/history boundary because of the roll
(the `rolled` field of the JSON report). A dataset-sourced mapping with no dataset
directory is a named failure pointing at the seeding, never a silent empty page. A
corrupt `state.json` is a named failure (exit 1) before any request, never a silent
"no drift". The
migration mode above is unchanged end to end: a cv-only push never loads the dataset,
never scans, never reads or writes `state.json`, and its report shape grows no keys.

### Seeding and the automated push procedure (D-U7, D-U6)

One-time, before the first update-mode push:

```bash
# 1. Seed the dataset from the migration's own inputs (cihr.json + extras;
#    historique/*.md stay static, phq is never seeded - D2). --yes overwrites
#    ONLY the files this seed writes and refuses foreign type files.
python scripts/seed_dataset.py --data-dir <data-dir> --yes --json

# 2. The seeding prints its equivalence proof (render-seeded vs render-cv,
#    per marker, records by id only). Re-prove any time without writing:
python scripts/seed_dataset.py --data-dir <data-dir> --check --json   # exit 1 = differs
```

The equivalence diff is the owner's single one-time go for the seeding
push (a one-time gate, not a per-update approval): the first update-mode
push reports `drift.status = "no_baseline"` and, after its verified
read-back, establishes `dataset/state.json`. From then on the chain is
fully automated (owner decision 3, 2026-12-20) - `update_entry.py`,
`preview.py`, `push_wp.py --apply --yes`, then the after-the-fact report
(page statuses, block diff, `rolled` items, `consent_signal`, `scan`) -
and it halts and asks the owner on exactly three anomalies:

1. a page diff holding anything besides the touched entry and its age
   rolls (the report shows it, ids and hashes only);
2. **drift** (D-U6): a marker block's live hash differs from its baseline
   - a hand edit inside the markers since the last push. Exit 2, the diff
   printed to stderr, zero PUT; the run proceeds over it only on the
   owner's explicit instruction with `--accept-drift --yes`, and the
   pre-write backup then holds the hand edit;
3. an **anti-leak hit**: the scan refuses (exit 2) before any network
   call, naming `id:field in location`, never the value.

## Workflow

Run every command below from this skill's own `.claude/skills/wp-portfolio-sync/` directory
(where `scripts/` and `wp-sync-config.json` sit beside each other) - `scripts/cihr_cv.py` is
relative to that working directory, not to the repository root or to `<data-dir>`.

```bash
# 1. Parse the CV XML (CIHR/CCV export)
python scripts/cihr_cv.py cv.xml --data-dir <data-dir> --json

# 2. First run only: discover WordPress pages, then fill config/mapping.yaml's page_id values
python scripts/discover.py --data-dir <data-dir> --json

# 3. Preview every planned change - no network write
python scripts/preview.py --data-dir <data-dir> --json

# 4. Push, dry run first (no --apply writes nothing)
python scripts/push_wp.py --data-dir <data-dir> --json

# 5. Push for real, only after reviewing the dry run
python scripts/push_wp.py --data-dir <data-dir> --apply --yes --json
```

The `/portfolio` command and the `wp-portfolio-agent` agent drive this same sequence with
the researcher's approval gates built in. `/portfolio update <type> <description>` (and the
agent's "Update mode" section) drives the update-mode chain below with NO per-step approval
(owner decision 3): its pauses are the three anomalies only.

Update mode, once the dataset is seeded and the mapping declares `source: dataset`
(the seeding procedure above ran once; a hand-started type file from
`templates/dataset.example.yaml` is equally valid, the loader reads the same shape):

```bash
# add one record (a YAML file inside --data-dir; --dry-run first writes nothing)
python scripts/update_entry.py add --type implications --data-dir <data-dir> --record new.yaml --dry-run --json
python scripts/update_entry.py add --type implications --data-dir <data-dir> --record new.yaml --yes --json

# then the same preview/push pair, now reading the dataset through the mapping:
python scripts/preview.py --data-dir <data-dir> --today <YYYY-MM-DD> --json
python scripts/push_wp.py --data-dir <data-dir> --today <YYYY-MM-DD> --json       # dry run
python scripts/push_wp.py --data-dir <data-dir> --today <YYYY-MM-DD> --apply --yes --json
# an anomaly stopped the run? drift: read the printed diff, then (only
# after the owner chose to) re-push knowingly - the backup keeps the edit:
python scripts/push_wp.py --data-dir <data-dir> --today <YYYY-MM-DD> --apply --yes --accept-drift --json
```

In update mode the chain runs without per-step approval (owner decision 3, 2026-12-20):
preview and dry-run are internal checks and the report comes after the fact; migration
mode keeps its two approvals.

### Reformat rollout (D-U8.3, owner decision 5 - an operator procedure, never automated)

What WordPress *really* does with the newlines an editor shows is measured on the site
itself, not on a test site and not in a session: the FIRST push carrying formatted blocks
is a deliberate operator action, ONE PAGE AT A TIME, with the owner present at the first
page. No script of this skill sequences it; this section is the procedure.

1. Pick one page. Confirm its live content is what the owner wants preserved outside the
   markers (the push never touches it, but the backup is the rollback path).
2. Dry run that page's mapping only if needed (`push_wp.py --data-dir ... [--today ...]`):
   `would-change` with every changed block `changed: true` is expected (the whitespace moved).
3. Push it: `push_wp.py --data-dir <dir> --apply --yes`. The pre-write backup fires before
   the PUT; the read-back after it is the verification AND the measurement.
4. Read the result: statuses `updated` with `reformats` rows mean the drift gate classified
   those blocks as formatting-only and the baseline migrated with the verified write. Then
   diff the backup against the read-back `content.raw` and record, DATED, what WordPress
   rewrote (entities re-encoded, `<br>` kept or dropped, blank lines eaten) in the
   measurement log below (R13).
5. Only then the next page. A page that refuses as `drift` after the classification carries
   a REAL hand edit inside its markers: read the printed diff with the owner, then either
   keep the edit (withdraw the entry's plan, fix the dataset) or overwrite knowingly
   (`--accept-drift --yes`, the backup holds the edit). A rollback is the backup: restore
   `backups/page-<id>-<timestamp>.html` as the page's `content.raw`.
6. The measured outcome below is the evidence that decides whether the `wordpress` profile
   needs adjusting - and it may ONLY ever be adjusted from a dated observation here, never
   from a guess.

**Measurement log (R13, one dated entry per rolled-out page, written by the operator when
the rollout runs; the formatter's local snapshot of 2026-12-22 proved DOM-equivalence for
every block type offline - task 3 - but local proofs are not site observations):**

- *(no live-site reformat measured yet as of 2026-12-22 - plan 4 coded the formatter, the
  classification and this procedure; the rollout runs with the owner present.)*

## Exit codes

`0` success; `1` failure (network, HTTP, unreadable input, a write that did not verify);
`2` refusal by design (missing or invalid argument or config, gate failure, `--apply`
without `--yes`, an output path outside `--data-dir`, `--data-dir` inside the repository,
missing credentials, an empty section). Every state-changing or network CLI accepts
`--json` and prints one JSON object on stdout besides its human text on stderr - on success
AND on a refusal or failure, where it is `{"error": ..., "exit_code": ...}` rather than
nothing, so a caller scripting against `--json` can tell the two apart without parsing
stderr. Secrets never appear in either.

## Guardrails

- **Markers only.** `markers` and `split` entries only ever replace content between the
  page's own `<!-- cvsync:MARKER -->` ... `<!-- /cvsync:MARKER -->` comments. Hand-written
  content outside the markers is never touched.
- **The N-year rule.** `ref_year`, `recent_window` and `recent_label` in `mapping.yaml`
  drive every renderer's recent/history split; none of the three has a code default.
  `preview.py` warns when `ref_year` has fallen behind the current year.
- **Exclusions and status filtering.** `config/exclusions.yaml` removes named dossiers from
  any section (financement, implications, services, distinctions - both subkeys).
  `excluded_funding_statuses` removes funding records by status (e.g. an application still
  under review).
- **Editorial texts are opt-in.** An entry's `editorial_texts: true` plus an existing
  `config/contributions.yaml` are both required before any assistant-adjacent prose is
  injected; without both, rendering is strictly factual.
- **The anti-fabrication gate is built into the push.** `verify_titles.py`'s `verify_mapping`
  runs inside `push_wp.py` before any network call, in dry run and in `--apply` (D6): every
  `<strong>` title in the rendered HTML must exist in the parsed CV, the entry's own extras
  file, or an approved static seed.
- **Raw content only.** `push_wp.py` reads and writes `content.raw` (`context=edit`), never
  `content.rendered` - a block-editor page or one holding shortcodes survives the round trip.
- **Read-back after every write.** A PUT's outcome (including a timeout) is confirmed by
  reading the page back and comparing every block; `updated` means verified, not merely sent.
- **Readable generated HTML (skill-local rule, owner decision 4: this is an exception OF
  this skill, not a workspace code-style rule - no R42, no `.editorconfig` change).** Every
  entry of generated HTML occupies its own line or lines, separated from the others: one
  table row per student, one paragraph per grant with its internal lines, one list item per
  entry; titles stand on their own line; no concatenation of entries without a line break
  (primary). Secondary, always subordinate: nested elements indented 2 spaces per level;
  inline elements (`strong`, `em`, `a`, `br`) stay inline with their text; attributes in a
  fixed order; no trailing whitespace; final newline. The mechanism is ONE deterministic,
  idempotent formatter, `scripts/html_format.py`, applied at the single exit point
  (`render.render_entry`, both modes, every renderer - the renderers still build condensed
  strings, D-U8.2); profiles `wordpress` (the shipped default, no blank lines inside a
  marker block) and `generic`, unknown ones refused (R8). The formatter MOVES WHITESPACE
  ONLY - it never unescapes an entity, alters an attribute byte or adds a tag - and
  `formatting_only` classification is defined by that parsed-token equality (see the drift
  bullet). Malformed HTML is a named refusal (`HtmlFormatError`, a `WpRefusal`), never a
  best-effort rewrite.
- **Hand edits inside the markers stop the recurring push.** `dataset/state.json` remembers
  the hash of every block as last verified; a mismatch before a write is the drift anomaly
  (spec D-U6): refused (exit 2), the diff shown, no PUT, until `--accept-drift --yes`
  overwrites knowingly. The migration mode's "never re-run" rule keeps its full force
  there - a cv-only push neither reads nor writes the baseline. The one classified
  exception (plan 4, spec D-U8.4): a mismatch whose LIVE and PLANNED blocks parse to the
  same token stream - same text, same links, only whitespace moved - is a `formatting_only`
  reformat, not a hand edit: it passes the gate, writes, and the verified read-back
  migrates the baseline. The classifier is strict by construction (either side unparsed,
  empty, or one token apart stays drift), so the refusal for REAL edits is unweakened, and
  `TestDriftClassification` pins both directions with fixture guards that make the two
  cases observably different.
- **Every write is backed up first.** `push_wp.py` snapshots a page's `content.raw` exactly as
  read, to `<data-dir>/backups/page-<id>-<timestamp>.html`, immediately before its PUT - so a
  hand-edit this push overwrites can still be restored by hand. Skipped on a dry run.
- **One-shot.** Once a page has been migrated, the website is the source of truth for it.
  Re-running this skill over content the researcher has since edited by hand is a mistake
  the agent is built to catch (`push_wp.py`'s dry run shows `would-change` on content that
  should have been left alone).
- **Secrets never printed.** `WP_APP_PASSWORD` and any cookie value stay out of every log
  line, exception message and `--json` report.

## Known limitations

- The anti-leak SCAN exempts two classes, both reported, never silent: withheld strings whose
  normalized form is shorter than `leak_scan.min_string_length` (a bare year or "oui" would
  accuse innocent text), and a value a PUBLISHED record of the same type carries at the same
  field path (shared enum words repeated across records - the projection remains the
  structural guarantee). The `exempt` rows name both; a count of withheld records and private
  fields (`confidentiality`) covers what the scan cannot chase.
- `consent_signal` judges the consent block AS RECORDED (given + ISO date + non-empty
  source). The tool never asserts a record lacks consent - it cannot know what happened
  off-dataset - so a signal row is not a finding about the student, only about the record.
- The drift baseline is established only by a VERIFIED push (read-back) or by seeding's
  first-update push; a first update-mode push before any baseline reports `no_baseline` and
  is protected by the seeding equivalence proof, not by a hash. Between a verified write and
  a hand edit that lands before the next push, drift is what stops the chain - the baseline
  is the whole defence, and it is per-marker hashes only, never block content.
- D-U8's formatter applies at `render_entry`'s exit (the seam plan 4 names), so the
  `split` sections are formatted in both sources. The generic `markers`/`replace` blocks
  (`wp_common.render_block`, a JSON key dump with at most a heading) do NOT pass through it
  yet: their HTML stays condensed. They rarely hold entry lists (a list of scalars renders
  as concatenated `<li>`, admittedly), and routing them through the formatter would widen
  the byte-frozen migration report's CONTENT for cv-only pages beyond what this plan
  scoped. A follow-up may wrap those two call sites in `format_html` (one line each, same
  classifier protections); until then `is_formatting_only` still keeps their drift check
  honest (condensed versus condensed, nothing to classify).

- `markers` and `replace` entries are outside the anti-fabrication gate's PER-TITLE coverage
  (their generic HTML puts arbitrary JSON keys in `<strong>`, which the gate cannot
  distinguish from a title); they are reported `not_covered` rather than title-checked. They
  ARE still scanned for a denylisted sensitive key reachable anywhere in their `cv_path`
  subtree (`sensitive_keys.json`, PR #50 review, H1) - a structural check, not a judgment
  that the rendered text is genuine. That gap is accepted rather than closed by cutting these
  two modes to `split` only: the operator confirmed they stay, since a researcher's own
  static page content (`replace`) and hand-placed blocks (`markers`) have no model-written
  text to fabricate in the first place - the anti-fabrication gate exists for `split`'s
  CV-driven renderers, where a wrong extras-file scope was the actual 2026-09-30 incident.
- French and English section/field labels of a CIHR/CCV generic-cv export are recognised
  (`cihr_labels.json`); an XML whose sections carry neither parses to zero records and
  refuses to publish (`cihr_cv.py` exits 1 rather than pushing "0 subventions"). The English
  strings are proven only against a fictitious fixture built from them, not a live export -
  verify against one before relying on a label outside that fixture's coverage.
- `render_phq` is invoked in the recurring update mode only: a dataset-sourced `phq`
  mapping entry (plan 2), never from the CV XML (D2). The migration mode ships no `phq`
  wiring; ThesisTracker (Phase 2) remains the intended automatic feeder of student records.
- `discover.py`'s pagination boundary (stopping on a 400 past the first page, spec section
  "fetch_pages") is not proven exact against every WordPress version's own off-by-one
  behaviour at the final page (PR #50 review, L4); accepted as a residual rather than fixed,
  since the empty-or-short-batch check already stops correctly in the common case and a
  wrong boundary here degrades to one extra or missing page in `config/pages.json`, caught at
  Step 2's researcher confirmation before anything is pushed.

## Layout

- `scripts/wp_errors.py`, `wp_config.py`, `wp_paths.py`, `wp_common.py` - exceptions, the
  `{value, provenance}` config reader, data-folder containment, shared helpers and the
  bounded HTTP client.
- `scripts/cihr_cv.py` - CIHR/CCV generic-cv XML -> JSON (no supervision parser, D2), reading
  `scripts/cihr_labels.json`'s French/English label synonym table.
- `scripts/parse_cv.py` - generic XML -> JSON, for a non-CIHR export.
- `scripts/render.py` - the HTML renderers (financement, implications, services,
  distinctions, and `render_phq` for Phase 2) plus `render_entry`, the only function that
  reads `config/`.
- `scripts/html_format.py` - the deterministic, idempotent, DOM-equivalent formatter of
  generated HTML (plan 4, spec D-U8): `format_html(html, profile)` (`wordpress`/`generic`/
  `raw`; unknown refused), `is_formatting_only(a, b)` (the parsed-token equality behind the
  drift gate's classification and preview's report key), and `dom_view(html)` (visible text
  per block + every href, for proofs). Moves whitespace only; malformed input is a named
  refusal; standard library only.
- `scripts/verify_titles.py` - the anti-fabrication gate, reading `scripts/sensitive_keys.json`
  for its `markers`/`replace` denylist scan.
- `scripts/push_wp.py` - mapping validation, page planning, and the push itself.
- `scripts/discover.py` - list WordPress pages (id, slug, title, link).
- `scripts/preview.py` - offline report of what `push_wp.py` would change.
- `scripts/dataset.py`, `scripts/dataset_schema.json` - the update-mode dataset loader,
  the whitelist schema table, the public projection and the anti-leak scan (no network,
  no consent gating).
- `scripts/update_entry.py` - the update CLI: add/update/retire/publish/unpublish one
  record of one type, schema-validated, dataset-file-only (`--dry-run`, `--yes`, `--json`).
- `scripts/seed_dataset.py` - the one-time seeding (spec D-U7): `dataset/*.yaml` from
  `cihr.json` + extras, deterministic id slugs, the equivalence diff (render vs render,
  records by id), `--check` re-proves without writing, `--yes` re-seeds over the files it
  writes, output stays inside `--data-dir`, and it never pushes.
- `scripts/dataset.py` also holds plan 3's push-side primitives: `consent_signal` (ids,
  non-blocking), `block_hash` (sha256 of the normalized block) and `load_state`/
  `save_state` for `dataset/state.json` (the drift baseline; a corrupt baseline is a named
  failure, never a silent "no drift").
- `scripts/render.py`'s dataset adapter (`dataset_items`, `dataset_age_rolls`) - projects a
  loaded dataset into the renderers' item shape and lists the records an ageing roll moves
  between blocks (the renderers themselves unchanged).
- `templates/mapping.example.yaml`, `templates/cookies.json.example`,
  `templates/dataset.example.yaml` - fictitious starting points; copy into
  `<data-dir>/config/` (mapping, cookies) or start a `dataset/` type file from the
  dataset example, and adapt.
- `scripts/Test/` - offline tests, no network, no real data folder.

## Tests

```bash
for f in .claude/skills/wp-portfolio-sync/scripts/Test/test_*.py; do python "$f"; done
```
