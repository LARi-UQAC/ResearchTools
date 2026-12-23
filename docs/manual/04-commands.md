<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-09-26
-->

# Commands (Slash Commands)

Chapter 04 of the ResearchTools manual. Back to [table of contents](../../README.md).

Invoked with `/command-name [arguments]` in any Claude Code session. All files live in
`.claude/commands/`.

| Command | What it does | Arguments |
|---|---|---|
| `/concis` | Concise mode for the rest of the session | No |
| `/slim` | Slim mode — ultra-minimal output (2 sentences, code only) | No |
| `/focus <topic>` | Scopes the session to one topic only | Yes — topic |
| `/ctx` | Audits context-window pressure (turns, topics, recommendation) | No |
| `/tikz [code]` | Validates TikZ code with the nine TikZ criteria of the `figure-review` skill; `--render` judges the picture too (off by default) | Optional — code or file |
| `/work-ugs-audit <folder> <rubric> <type>` | Grades undergraduate PDF reports with local models only through the `work-ugs-audit` agent, which never reads a report | Yes — reports folder, rubric file, type |
| `/test [module]` | Runs project tests following `.claude/rules/testing.md` | Optional — module/file |
| `/doc <target>` | Generates or updates documentation for a file or function | Yes — file/function |
| `/latex [args]` | Diagnoses and fixes LaTeX errors from the `.log` or open file | Optional — specific error |
| `/texcheck [subcommand] [files]` | Measures LaTeX manuscript hygiene via `latex-hygiene`: forbidden characters, AI-usage risk score, prose/accepted word counts, abstract length, brace balance, `changes`-argument corruption, cite-key coverage. Also applies a machine-readable audit plan (`patch`), scans for post-write corruption (`scan`), and resolves/builds the tracked or accepted PDF (`accept`, `build`). Measures only — a found defect goes to `latex-writer`/`/auditpaper` to fix | Optional — one subcommand (`chars`/`aiscan`/`wc`/`abstract`/`braces`/`par`/`citecov`/`patch`/`scan`/`accept`/`build`) + files, or none for `all` |
| `/ref <citation>` | Formats and validates an academic reference (UQAC/LAR.i style) | Yes — reference |
| `/litreview <topic>` | Full autonomous literature review: search → validate → synthesize → comparison table → research map of the open future works → typed hypotheses + contributions → objectives → context → novelty checklist | Yes — research topic |
| `/litupdate <review.tex>` | Incrementally update an existing review with new papers: windowed search → delta dedup → validate/grade → re-map of the open future works → preemption check of gaps and hypotheses (deliberation + scholar-evaluation) → dated `\added{}` copy `_up_YYYYMMDD.tex` + CHANGELOG. Schedulable (draft + REVIEW REQUIRED when unattended) | Yes — existing review `.tex` |
| `/auditreview [file or text]` | Audit an existing review: validate references, flag errors, novelty checklist, executable improvement plan | Optional — file/text/IDE file |
| `/auditpaper [file or text]` | Audit a complete paper: references, methodology, results, discussion, future works — Scopus validation + cross-review + improvement plan | Optional — file/text/IDE file |
| `/auditthesis [main.tex or dir]` | Full UQAC thesis audit: front matter, jury, hypothesis flow, chapter structure, references, figures, equations, acronyms, LLM-style, bilingual résumé/abstract, UQAC formatting | Optional — path/dir/IDE file |
| `/bibclean [file.bib]` | Clean and validate a BibTeX file: required fields, author normalization, duplicates, DOI enrichment, SJR quartile, publisher approval check | Optional — `.bib` file/IDE file |
| `/submitcheck <file.tex> <journal>` | Check submission readiness for a target journal: page count, sections, reference style, abstract length, keywords, anonymization | Yes — `.tex` file + journal |
| `/replyreviewer` | Point-by-point LaTeX response letters + track-change markup in the paper via the `changes` package (one letter per reviewer file) | Yes — see below |
| `/loopdev [--score N] [--no-merge-pr] "<feature request>"` | A procedure the session follows through the `loop-engineer` skill: ask the owner the review bounds, declare them with `loop_bounds.py init`, run design → plan → code → comment → test → review → score → correct, record each round with `tick`, and stop at the composite gate (tests green, no CRITICAL/HIGH, aggregate ≥ `--score`, default 90) or at the first bound reached. The driver flag `--loop` is not wired. On a gate pass, pushes the branch and opens a PR (unless `--no-merge-pr`) — the merge to a protected branch stays human-gated | Optional `--score`, `--no-merge-pr`; the bounds are asked, not passed |
| `/opt-local-vram-llm <base-tag> --role <writer\|coder>` | Tunes a local Ollama model for this GPU: sweeps `num_ctx` against the KV cache type, applies the admissible/fast-enough/largest-window objective, declares the tuned tag as a role candidate. Restarts the Ollama daemon once per KV cache type during the sweep. Stops before adoption — prints the `model_resolver.py --qualify` command and never runs it, since adopting changes what every local agent executes | Yes — base tag + `--role`; optional `--throughput-floor`, `--kv`, `--keep-vision`, `--dry-run` |
| `/talk <paper>` | Accepted paper → conference talk: six opening questions (audience, duration, target, aspect, PDF format, ending), build contract, one deck model rendered to PowerPoint / Beamer / self-contained web, timed speaker notes at 130 wpm, visual QA loop | Yes — paper path + optional flags |
| `/word2latex` | Convert a Word `.docx` template to a faithful LaTeX source (pandoc + standard patch sequence) | Yes — `.docx` path |
| `/finish-branch` | Run the `finish-branch` skill: before the PR, mirrors and all checks; after the merge, the clean-up dry run with `-Refresh` (`-Yes` only on the owner's request) | Yes — branch name |
| `/pdf2md run <pdf> -o <dir>` | Convert a PDF with no LaTeX source into markdown for `thesis-auditor`'s content checks. `run` is a DRY RUN without `--yes` (reports the bootstrap plan, launches nothing; a failed bootstrap stops it). Two output layouts via `postprocess --layout thesis\|single`: `thesis` (default) makes `<dir>` play the role of a project's `src/` — `<dir>/main.md` linking everything, `<dir>/content/*.md` (`Introduction.md`/`chapitreN.md`/`Conclusion.md`), `<dir>/assets/*.md` (`bibliography.md`, `ref.md`) and `<dir>/assets/figures/`; `single` keeps an article or a talk source as ONE `main.md` plus `assets/bibliography.md` — `repair`, `fix`, and `validate --vlm-check` refuse a single layout (exit 2), `validate` and `--fidelity` accept it. Not auto-discovered by `thesis-auditor`'s own directory resolution, which needs a real `main.tex` and `\input{}`/`\include{}` macros. Bootstraps `mineru`/`mineru-llama-cpp` (pinned versions, settings in `pdf2md-pipeline.json`)/model/config, starts the VLM server directly (bypassing a Windows-broken `mineru-kit vlm-server`) with a real `--image-min-tokens` accuracy fix, runs the conversion, strips the running-header splice defect, restructures the bibliography BibTeX-like, then validates against an independent second PDF reader chapter by chapter (words/sections/tables/figures/citations/rough-equation-estimate), with `--fidelity` (content check: lost headings, missing or reordered paragraphs, embedded images) and `--vlm-check` (a local vision model, loopback-only `base_url`, verifies the formulas of math-heavy pages), then a `repair` stage (dry run unless `--yes`, originals backed up) for what can be fixed mechanically, and a `fix --model TAG` stage (bounded loop with a local vision model, `--yes` to write) that recovers only LOST numbered equations by default — `--rewrite-formulas` opts in to also rewrite a formula whose meaning may be wrong, since a measured run once changed the meaning of an already-correct one. Run it with the `.venv-pdf2md` interpreter, never `.venv-skills` (see the pdf2md row of chapter 06) | Yes — PDF path + `-o <dir>`; optional `--tier`, `--port`, `--yes`, `--layout thesis\|single` |
| `/fetchform <https-url> [dest]` | Fetch one official PDF form (any institution), validated, and report its SHA-256. Refuses anything that is not a PDF served over https, and writes nothing when it refuses | Yes |
| `/geolocalisation` | Map a review corpus's study locations from its `.bib`: draft study-location table (confidence + per-paper provenance), human review, then CSV/KML/GeoJSON/PNG/HTML + per-country count. Optional `--full-text` PDF scan. | Optional — `.bib` file/dir/IDE file |
| `/recommendation-letter` | Generate a support / recommendation / appreciation / acceptance / dispense letter in LaTeX → PDF from a candidate's files (two tracks; candidate status + funding provider; paired invitation). | Optional — folder / paths / IDE file |
| `/cv` | Draft, refresh, or tailor the narrative CV-FRQ / tri-agency CV to one grant competition via the `narrative-cv-writer` agent: durable master contributions inventory, ranked by keyword overlap against the competition's own objectives, drafted through `scientific-writing`, rendered to LaTeX/PDF + plain text. `--refresh-only` updates the inventory with no draft produced. | Yes — competition + objectives text/path + language + portal variant |
| `/rt-dashboard` | Start the rt-observe dashboard on loopback and open it: mirror matrix, fan-out canvas, plan progression, services and sessions. Wraps `rt-dashboard.ps1` / `.sh` / `.bat`, which need no Claude Code. `--dry-run` names the interpreter, the bind address and every TTL and starts nothing | Optional — `--dry-run`, `--open`, `--port <n>`, `--json` |
| `/opt-local-stt-vram` | Score speech-to-text models for this GPU beside the resident local LLM and print one selection table: word error against your own reference words, live-caption speed, dedicated VRAM, and how much of the LLM each pushes out of VRAM (a gate). Downloads the models, one fresh process each; `--dry-run` writes nothing, `--rescore` recomputes a saved run. Never edits the voice panel's config | Yes — `--reference <folder>/reference.txt --out <dir>`; optional `--model NAME:COMPUTE ...`, `--language`, `--dry-run`, `--rescore`, `--json` |
| `/abstract [paper.tex]` | Extract a paper's own content and draft (or refresh) its abstract, grounded in its own contribution/method/results/limitations rather than a paraphrase; for a UQAC thesis, drafts the Résumé (French) + Abstract (English) pair from the same extraction. Confirms before overwriting existing content | Optional — `.tex` path/IDE file |
| `/expertfinder` | Find university professors closest to a set of expertise keywords in a user-supplied location via the `professor-expertise-finder` agent: reuses or builds a verified department/faculty-list table, ranks professors with a /5 rubric grounded in Scopus-verified recent articles (`scopus` + `extract-contributions`), and supports test mode, an exclusion list, an optional reviewers reference file, and a batch allocation mode (no-reuse, one-university-per-evaluator, conflict-of-interest) | Optional — location + keywords, or `--test`/`--exclude`/`--reference`/`--batch` flags |
| `/portfolio` | One-shot migration of a researcher's final CIHR / Canadian Common CV XML export into their WordPress portfolio via the `wp-portfolio-agent` agent: parse, discover WP pages (first run only), preview and pause for approval, dry-run the push, push for real only after explicit approval, verify the public pages. No student data is ever read from the XML | Yes — CV XML path + `--data-dir` (outside the repository) |
| `/portfolio update <type> <description>` | Recurring update mode: one new entry (grant, student, implication, service, distinction) added to the researcher's dataset and pushed AUTOMATED via the agent's update flow — preview and dry-run are internal checks, the chain reports after the fact, and only an anomaly (a diff beyond the entry and its age rolls, hand drift, an anti-leak hit) stops and asks. Requires the one-time seeded dataset (`seed_dataset.py`, the plan-3 procedure) and a mapping entry declaring `source: dataset`; `--accept-drift` only on the owner's explicit instruction | Yes — entry type + one description sentence; `--data-dir` |
| `/project-plan <sources> [folder]` | Quote or requirement docs -> priced, risk-weighted LaTeX submission via the `project-plan` skill: hours, contingency by risk level, matrices, weekly Gantt, banks vs blended rate at minimum cost; regenerates after any change of hours, dates or rates | source files; project folder |

<!-- local-coding:begin -->
The hook `review-loop-guard.py` refuses a review skill until `loop_bounds.py init` has declared the bounds. Whether a review typed by hand reaches the hook is unverified, so run `init --max-rounds 1` first as the one-shot. The full process, the plan header and the choice of executor are in [chapter 11](11-local-coding.md).
<!-- local-coding:end -->

Full detail for `/rt-dashboard`: see [10-rt-observe-dashboard.md](10-rt-observe-dashboard.md).

## `/concis` — Concise mode

Activates for the rest of the session: max 5 sentences for short answers, structured
bullets for long answers, no preamble, no trailing summary, code written directly with
WHY-only comments. Responds in French unless the active file is in English.

**File:** `.claude/commands/concis.md`

## `/focus <topic>` — Session scope

Restricts the session to a single topic; everything outside it is ignored. Responds in
French unless the active file is in English.

**File:** `.claude/commands/focus.md`

## `/ctx` — Context window audit

Reports, in under 10 lines: estimated exchange turns, top 3 context-consuming topics/files,
a low/moderate/high pressure level, and a `/compact` recommendation when needed. Reads no
additional files. Responds in French.

**File:** `.claude/commands/ctx.md`

## `/tikz` — TiKZ validation

Validates TiKZ code (from `$ARGUMENTS` or the IDE file) with the [`figure-review`](06-skills.md) skill. The rules are no
longer kept in the command: it judges every criterion of `.claude/skills/figure-review/assets/figure_criteria.json`
whose `applies_to` contains `tikz` (nine: node line breaks, backgrounds + scaling, arrows clear of shapes, arrows not
overlapping, arrows perpendicular, shape spacing, text on arrows, anchoring, TiKZiT compatibility). A criterion that
needs the `source` is judged on the code, one that needs the `image` on the rendered picture.

Rendering the figure to PNG is the `--render` option of `figure_render.py`, off by default; pass `--render` in the
arguments to turn it on. Without it the `source` criteria are judged on the code and the `image` criteria are named as
not judged.

For each violation: cites the line, explains the cause, provides corrected code directly.

A figure generated by the `drawio2tikz` skill is exempt from `tikz_anchored_positioning` and `tikz_simple_for_tikzit`
(it uses absolute coordinates by design); every other criterion is still checked.

**File:** `.claude/commands/tikz.md`

## `/work-ugs-audit` — grade undergraduate reports

Grades a folder of undergraduate student reports (PDF) against a rubric with local models only, through the
`work-ugs-audit` agent, which never reads a report. Arguments: the reports folder, the rubric file (JSON, Markdown, text
or PDF) and the assessment type. The agent prepares the folder, takes your rubric as written (every section kept whole, no confirmation step), runs the grading and scores every section,
presents the batch verdict from numbers only and, if the totals fall out of band, offers a calibrated second loop; a
third loop needs your explicit answer. The annotated PDFs and the correction annex are written inside the work folder
`_correction/`. See the [`work-ugs-audit`](06-skills.md) skill for the driver and the three model roles.

From a terminal, without the agent, `report-ugs-correction.bat "<reports folder>" --work "<reports folder>\_correction"` prepares
when needed, grades every report with one progress line per step and per item, calibrates the batch and prints a summary; the same
line run again resumes after a stop. To run again the reports that ended blocked, and see each item as it is judged:

```powershell
$py = "<clone>\.venv-skills\Scripts\python.exe"
& $py "<clone>\.claude\skills\work-ugs-audit\scripts\ugs_driver.py" run --work $work --reports $reports --loop 1 --retry-blocked --plain
```

Add `--only R03` for a single report and `--dry-run` to see what would be reopened without writing anything.
`ugs_driver.py preflight --work $work --reports $reports` checks in seconds that every page fits the context window. The
`.bat` cannot lift a block: it resumes, and a resume reuses the blocked records.

To correct the annex of a report by hand, edit `<work folder>\loop-1\R01\annex.html` in a text editor, close the annotated PDF,
then put your annex in place of the automatic one (no model call, and the report keeps its automatic annex if anything fails):

```powershell
.\report-ugs-correction.bat annex --work "<reports folder>\_correction" --report R01
```

Options and the rule to edit after the last `assemble` are in the [`work-ugs-audit`](06-skills.md) skill.

**File:** `.claude/commands/work-ugs-audit.md`

## `/test [module]` — Run project tests

Reads `.claude/rules/testing.md`, selects the correct venv, runs the tests, and reports
**passed / total** with short error messages and likely causes.

**File:** `.claude/commands/test.md`

## `/doc <target>` — Documentation generator

Generates documentation following `.claude/rules/code-style.md` (Python Stage-N module +
Purpose/Inputs/Outputs docstrings; C# `/// <summary>`; LaTeX/Markdown equation formatting).
Documents WHY, not WHAT. Responds in French unless the active file is in English.

**File:** `.claude/commands/doc.md`

## `/latex` — LaTeX diagnosis and fix

Reads `out/*.log` first for exact error lines, cites the line, explains the cause, and
applies the fix directly. Priority checks: `\resizebox` wrapping a `backgrounds`-library
tikzpicture, `\\` in a `text centered` node, `\addcontentsline` order. States whether a
two-pass recompilation is needed. Responds in French.

**File:** `.claude/commands/latex.md`

## `/ref <citation>` — Academic reference formatter

Formats and validates references per UQAC / LAR.i rules.

**Accepted publishers:** IEEE, Springer, Elsevier, Taylor & Francis, Cambridge, Wiley, IET,
IOP, ACM, MDPI, ASME, ACME, BioMed Central (BMC). Any other publisher requires professor approval. Provides: full LaTeX
reference, clickable DOI via `\href`, a 0–100 % confidence level with justification, and an
introductory sentence. Never fabricates a reference or DOI.

**File:** `.claude/commands/ref.md`

## `/replyreviewer` — Peer reviewer response generator

Generates a formal LaTeX response letter per reviewer comment file and applies track-change
markup directly in the paper using the `changes` package. The reviewer ID (`id=RN`) in each
`\added`, `\replaced`, or `\deleted` command is the permanent, visible link between the paper
modification and the response letter. Delegates to the `reviewer-response` agent.

**Full command syntax:**

```
/replyreviewer --paper <paper.tex> --reviewers <r1.txt> [r2.txt ...] [--title "Title"] [--editor "Name"]
```

Example:
```
/replyreviewer --paper sn-article.tex --reviewers .\reviewers\R1.txt .\reviewers\R2.txt --editor "Zhouping Yin"
```

| Argument | Required | Description |
|---|---|---|
| `--paper <path.tex>` | Yes | Path to the original LaTeX paper |
| `--reviewers <files>` | Yes | One `.txt` file per reviewer; first = R1, second = R2, etc. |
| `--title "..."` | No | Paper title for the letter header; extracted from `\title{}` if omitted |
| `--editor "..."` | No | Editor name for the salutation; defaults to `[EDITOR NAME]` if omitted |

**What the agent produces:**

1. **One LaTeX response letter per reviewer** — `<basename>_response_R<N>.tex`, each with a
   formal opening, General Comments, point-by-point Specific Comments, and a Scopus-validated
   References Added section with clickable DOIs.
2. **Annotated original paper** — `\added[id=RN]{}` / `\replaced[id=RN]{}{}` / `\deleted[id=RN]{}`
   markup, grammar-only fixes applied directly, and `\usepackage{changes}` with one
   `\definechangesauthor` per reviewer (R1 blue, R2 red, R3 orange, R4+ purple) added to the
   preamble automatically.

**Comment categories processed:** a language comment is coded `G` (grammar or spelling, a direct fix
with no markup) or `S` (style, `\replaced[id=RN]{new}{old}`). Its finer categories come from the
`language-review` skill table (`.claude/skills/language-review/assets/language_categories.json`),
shared with the research auditors and the undergraduate grader. Content comments use these codes:

| Code | Category | Paper change |
|---|---|---|
| SC | Scientific issue | `\added[id=RN]{...}` |
| M | Methodology addition | `\added[id=RN]{...}` |
| R | Results addition | `\added[id=RN]{...}` |
| D | Discussion addition | `\added[id=RN]{...}` |
| FT | Figure / table issue | `\added[id=RN]{...}` new float |
| EQ | Equation issue | `\replaced[id=RN]{}{}` or `\deleted[id=RN]{}` |
| REF | Reference suggestion | Scopus-validated, `\added[id=RN]{\cite{}}` |
| Q | General quality | `\added[id=RN]{...}` |
| MAJ | Major revision | `\replaced[id=RN]{}{}` / `\deleted[id=RN]{}` |

**Prerequisites:** `SCOPUS_API_KEY` set; campus network or VPN active.

**Related commands:** `/auditpaper` (full audit before/after revision), `/bibclean`
(clean the `.bib` after adding references), `/ref` (format individual references).

**File:** `.claude/commands/replyreviewer.md`

---
[← 03 Token management](03-token-management.md) | [Table of contents](../../README.md) | [05 Agents →](05-agents.md)
