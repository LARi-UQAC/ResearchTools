<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-09
-->

# Rule rationale and full texts

This page is NOT loaded into sessions. It holds the evidence, the measurements and the long forms that the
rule files used to carry, moved here lossless on 2026-12-07 (Issue #129) so that the rule files keep
the rule and a short justification. Each rule file points here with "Evidence:". Search it with Grep on a
rule number.

## Full text of `.claude/rules/workflows.md` before the diet


Common task flows in this workspace. Each maps a goal to the command, the agent it drives,
and the output produced. Full arguments are in `README.md`.

### Research and writing flows

| Goal | Command | Agent / skill | Output |
|---|---|---|---|
| Literature review on a topic | `/litreview <topic>` | `scopus-researcher` | Structured review, PRISMA + gap/coverage/Pareto matrices, hypotheses, BibTeX |
| Incrementally update an existing review with new papers | `/litupdate <review.tex>` | `litreview-updater` | Dated `\added{}` copy `_up_YYYYMMDD.tex` + CHANGELOG; preemption verdict (gaps/hypotheses still novel?); schedulable (draft + REVIEW REQUIRED unattended) |
| Find or validate one reference | `/scopus`, `/ref` | `scopus` skill | Validated metadata, formatted reference, clickable DOI |
| Audit an existing review | `/auditreview [file]` | `scopus-auditor` | Reference validation + executable improvement plan |
| Audit a complete paper | `/auditpaper [file]` | `paper-auditor` (+ `scholar-evaluation`) | Track-change markup plan + ScholarEval score |
| Audit a UQAC thesis | `/auditthesis [main.tex]` | `thesis-auditor` | Front-matter, hypothesis-flow, and formatting audit plan |
| Audit a UQAC thesis proposal | by name | `thesis-proposal-auditor` | Proposal-specific audit plan (<=35 pages body) |
| Clean a `.bib` | `/bibclean [file.bib]` | `bib-cleaner` | Cleaned `.bib` + report (dedup, DOI enrichment, SJR) |
| Respond to reviewers | `/replyreviewer ...` | `reviewer-response` | One letter per reviewer + traceable `changes` markup |
| Check submission readiness | `/submitcheck <tex> <journal>` | `submit-checker` | Pass/fail submission checklist |
| Build a submission package | by name | `cover-paper` | Hidden cover letter, title page PDF, author profile PDF, graphical abstract (Canva MCP + FigureLabs prompt) |
| Integrate a thesis + conference papers into one journal manuscript | by name / "extend this paper to a journal version" | `thesis-to-paper` | Submission-ready journal `.tex` (+ sections, refs, PDF), content-delta matrix, disclosure letter; multi-session checkpoint protocol |
| Iterate a manuscript/review to a target ScholarEval score under a budget | by name / "improve this to a ScholarEval target" | `authoring-loop` (author on Fable 5, audit with `scholar-evaluation` on Sonnet/Haiku) | Improved `.tex` + per-iteration ScholarEval scores, `authoring-loop-log.md`, learnings written to memory by `local-writer` |
| Build the conference talk from an accepted paper | `/talk <paper>` | `paper2talk` skill / `talk-builder` | Deck (PowerPoint, Beamer, or self-contained web) on the lab gabarit + timed speaker notes, projector-grade figures, slide-size and paper PDFs |
| Fetch an official PDF form (any institution), validated | `/fetchform` | `form-service` skill | The PDF plus its SHA-256; nothing written on refusal |
| Convert Word to LaTeX | `/word2latex <docx>` | `word2latex` skill / `word-to-latex` | Faithful `.tex` matching the `.docx` |
| Draft a recommendation / support / appreciation / acceptance / dispense letter | `/recommendation-letter` | `recommendation-letter` skill | LaTeX letter(s) compiled to PDF in `out/` |
| Draft, refresh, or tailor the narrative CV-FRQ / tri-agency CV to one grant competition | `/cv` | `narrative-cv-writer` agent (+ `narrative-cv`, `scopus`, `extract-contributions`, `scientific-writing` skills) | LaTeX/PDF + plain-text CV in the profile's `cv.project_dir`, durable inventory refreshed |
| Migrate a researcher's final CIHR / Canadian Common CV XML export into their WordPress portfolio, once (the web is the source afterwards, no student data) | `/portfolio` | `wp-portfolio-agent` agent (+ `wp-portfolio-sync` skill) | Pushed portfolio sections between `cvsync` markers, a per-page report, a public-page check |
| Measure LaTeX manuscript hygiene (forbidden characters, AI-usage score, word count, brace balance, citation coverage) | `/texcheck` | `latex-hygiene` skill | Hygiene report / AI-usage score / word count |
| Ask whether the toolkit is correctly deployed to every harness, and which empty mirror cells are deliberate | `python .claude/skills/rt-observe/scripts/rt_state.py` | `rt-observe` skill | Mirror matrix (canonical definitions x harness dialects, eight states), registry integrity, repo green stamp and profile, plan progression, MCP roster, local models, vault daemon, sessions |
| Watch that state on a page instead of reading a dump | `/rt-dashboard`, `.\rt-dashboard.ps1 -Open`, `sh ./rt-dashboard.sh --open`, `rt-dashboard.bat`, or the VS Code task | `rt-observe` skill | A loopback dashboard: the matrix as one grid per definition kind, the fan-out diagram, the plan timeline, the receipt rail and the session strip. `-DryRun` names the interpreter, the bind address and every TTL and starts nothing |
| Apply an audit plan to a `.tex`, post-write scan, resolve and build the PDF | `/texcheck patch` / `scan` / `accept` / `build` | `latex-hygiene` skill | Patched `.tex` + `FAILS:` list, scan report, accepted `[final]` source, build report (`errors= undefined= doi_links= pages`) |

### Local delegation flows

Keep the top cloud model as orchestrator and push token-heavy generation to local models on
the GPU. Each local agent runs on a cheap cloud model (Haiku) that frames the task and drives
a local model over `ollama_bridge.py` (Ollama's HTTP API); the bulk output is generated
locally and free. Claude Code has one API endpoint per process and no per-subagent endpoint,
environment or provider (Claude Code documentation, sub-agents and LLM gateway pages, read
2026-10-17), so a subagent cannot be pointed at Ollama while the main session stays on
Anthropic. That, and not the subscription, is why local models are reached through this bridge
from a Haiku wrapper.

| Goal | Agent | Model | Output |
|---|---|---|---|
| Docstrings, code comments, Markdown docs, CHANGELOG, Obsidian summaries | `local-writer` | haiku wrapper + the resolver's writer-role model (bridge) | Rule-compliant text written to the target file |
| Code against a spec/failing test, refactor snippets, scaffolds | `local-coder` | haiku wrapper + the resolver's coder-role model (bridge) | Minimal, style-matched code edits |
| Tune a local Ollama model's context window and KV cache type for this GPU | `opt-local-vram-llm` skill (`/opt-local-vram-llm`) | measured sweep against `optimize_ollama.evaluate_rung` | Tuned `-gpu` tag, `local-model-config.json` measurement, candidate declared in `local-models.json` |
| Choose the voice panel's speech-to-text model for this GPU, measured beside the resident LLM | `opt-local-stt-vram` skill (`/opt-local-stt-vram`) | one child process per candidate, per-process VRAM counters, the operator's reference words | Scored selection table (`stt_bench_table.md`) + JSON report; the `observe-config.json` keys to edit, never edited |
| Budget-bounded develop-and-improve loop | `loop-engineer` skill (`/loopdev`) | Fable 5 orchestrates; Opus plans; Sonnet executes/reviews; local agents generate | Branch + PR at the human merge gate, `PROCESS.md` + score ledger |
| Persist and reuse learnings in the Obsidian vault (during a loop) | `local-writer` (write) + `local-coder` (read) | haiku wrappers + bridge | Atomic notes in `30_Ressources/`, project logs in `10_Projets/`, no daily note; single serialized writer, the outbox is the write path, not a fallback |
| Run a nightly local-coding pipeline with no Claude Code involved: one aider process per plan, a writer model and a reviewer model that never edits code, each stage with its mandatory skill | `aider-setup` skill (daytime setup) + `aider-night.ps1`/`.bat` (the night itself, a plain `cmd` entry point) | two local Ollama tags (writer, reviewer), resolved from `model-settings.yml`, never Claude | Commits per plan step on a working branch, `audit.md`, a pushed branch with no merge; plans follow the shape R26 fixes below |

The KV cache type is a daemon-wide environment variable that Ollama reads only at daemon
start, not per request. `opt-local-vram-llm` therefore restarts the daemon once for each
value it sweeps, proves the restart actually took the new value by reading `server.log`
rather than trusting the restart script's exit code, and restores the original value if the
sweep fails or is interrupted, so the machine is never left on a value chosen by a search
that did not complete.

Bridge rule: the local model sees only the prompt (no repo, no conversation), so every rule
constraint and input must be in the prompt; write it to a scratchpad file and hand that file
to `ollama_bridge.py --prompt-file <file> --role <writer|coder>`, which speaks Ollama's HTTP
API. Never `ollama run`, and never a model name: the bridge asks `model_resolver.py`, the
only thing that names a tag, and a resolver naming no qualified model is an explicit stop -
there is NO fallback tag. `--role` decides which qualified tag comes back, so the coder
agent stops being served the writer model. LiteLLM (`~/.litellm/ollama.yaml`) is optional
(keep-alive / context tuning only).

Restarting the daemon (after any `OLLAMA_*` change, since it reads them once at start):
`.\.claude\skills\opt-local-vram-llm\scripts
estart-ollama.ps1`, which lives inside the
skill that owns the daemon axis. Never `Stop-Process -Name "ollama*"` by hand - Ollama
runs the model in a CHILD process named `llama-server.exe`, which that pattern does not
match, so the child survives and keeps its slice of VRAM. Up to three orphaned instances
were seen this way, and they produced a false throughput measurement before anyone noticed
the card was shared. The script kills both names, verifies against `nvidia-smi` that the
memory actually came back, and prints the `OLLAMA_*` values the restarted daemon now has.

#### Switching the Claude Code session itself between three identities

Separate from the bridge above: this redirects the Claude Code SESSION itself, not an agent -
there is no cloud orchestrator in this mode. `model_resolver.py` IS consulted, though, since
the PR #61 review (R2): `scripts/local/claude-switch.ps1`'s default local tag is never a
hardcoded literal, it is resolved the same way local-writer/local-coder resolve theirs.
`scripts/local/claude-switch.ps1`, dot-sourced, exposes three functions: `claude-ollama` (alias
`claude-local`), `claude-augure`, and `claude-cloud`. Since Ollama's 2026-01-16 update exposes a
native Anthropic-compatible `/v1/messages` endpoint, no LiteLLM proxy is needed for the local
path: Claude Code points `ANTHROPIC_BASE_URL` straight at Ollama. `claude-augure` (added
2026-10-15) is a third identity on the SAME shape - a different endpoint
(`https://api.augureai.ca/v1`) and a different key (`AUGUREAI_API_KEY`) - for when the operator
wants Claude Code billed/routed through AugureAI instead of the default Anthropic account.
Three identities sharing one save/restore mechanism (below) rather than two, so the per-shell
bookkeeping could no longer assume only one "away" state existed at a time.

What is verified, what is unsupported and what is untried (Claude Code documentation, read
2026-10-17). `claude-switch.ps1` sets `ANTHROPIC_AUTH_TOKEN`, which takes precedence over the
subscription login, whereas `ANTHROPIC_BASE_URL` alone would keep the subscription. The switch
works and was measured on this machine, but Anthropic documents that it does not support
routing Claude Code to non-Claude models through a gateway, and Remote Control is unavailable
while the base URL is not api.anthropic.com. A model ID Claude Code does not recognise is
assumed to have a 200K window unless `CLAUDE_CODE_MAX_CONTEXT_TOKENS` is set (`claude-ollama`
sets it from the `session` role window); whether that variable is capped at the model's own
window is not documented and is untried here.

Three-step process, always in this order:

1. **Measure the candidate tag for this GPU before switching to it.** Which tool depends on
   whether the model is GPU-resident:
   - Fits in VRAM: `opt-local-vram-llm` skill (`/opt-local-vram-llm` or `tune-new-model.ps1`),
     sweeps `num_ctx` against the KV cache type via `vram_optimizer.py`, writes the result to
     `.claude/local-model-config.json`.
   - Too large for VRAM, runs on CPU/RAM (e.g. a 27B model on a 6GB card):
     `aider-thread-probe.py --mode sweep --model <tag> --num-ctx <n> --threads <rungs>
     --repeats 3 --json <out>` (in `.claude/skills/aider-setup/scripts/`), which sweeps thread
     counts and reads back decode tok/s, CPU percent, and page-in rate from the real
     daemon/OS counters rather than guessing. Bake the chosen values into a Modelfile
     (`FROM <base-tag>`, `PARAMETER num_ctx ...`, `PARAMETER num_thread ...`, the measurement
     and its date in a comment) and `ollama create <new-tag> -f <Modelfile>`.
2. **Register the measured tag with the resolver.**
   `model_resolver.py --adopt-role session <tag> --reason "<measurement, verbatim>"` writes
   `current_by_role.session` in the gitignored, machine-local `local-model-state.json` - no
   qualification run, since there is no `session`-kind task in `qualification/tasks.json` to
   grade it against (unlike `writer`/`coder`, this role has no executable oracle: "is this a
   good interactive chat session" is not a thing a frozen task set can check). Refuses without
   `--reason` (R4) and refuses a tag that is not installed. Deliberately NOT declared in
   `local-models.json`: that file's candidates feed `--matrix`, which checks every entry
   against `local-model-config.json`'s GPU-residency sweep, and a thread-sweep-measured tag has
   no entry there - declaring it would print a false "NOT RUNNABLE".
3. **Switch.** `. .\scripts\local\claude-switch.ps1` once per shell, then:
   - `claude-local` (or `claude-ollama -Model <tag>`) - with no `-Model`, resolves the
     adopted `session` tag; refuses to switch, and never launches `claude`, when Ollama is not
     reachable, when the resolver has nothing to offer and no `-Model` was given either, or
     when the resolved/given tag is not actually in `ollama list` (a reachable port is not
     proof the MODEL is there).
   - `claude-augure` - refuses with nothing touched if `AUGUREAI_API_KEY` is unset; otherwise
     clears any Ollama-routing vars a prior `claude-ollama` call left behind, then points at
     AugureAI's endpoint with that key.
   - `claude-cloud -SessionName <name>` - clears every local/Augure-routing env var, restores
     the caller's ORIGINAL `ANTHROPIC_API_KEY` (whatever was there before the first hop away
     from it, via either `claude-ollama` or `claude-augure` - never an intermediate value from
     whichever identity ran in between), and returns to Anthropic. `-SessionName` on any of the
     three sets the terminal window title only (`[LOCAL]`/`[AUGURE]`/`[CLOUD] <name>`), for
     telling parallel terminal windows apart when several Claude Code sessions run at once -
     it has no functional effect, since each PowerShell process already has its own isolated
     environment.

Measured and baked 2026-10-08, adopted for the `session` role 2026-10-09: `qwen3.8-maxctx:latest`
(`num_ctx=262144`, `num_thread=14`), chosen for maximum context window (a 170-page thesis for
`/auditthesis`) over speed - 0 of 66 layers fit on a 6GB card at that window, about 2.4 tok/s
decode, heavy pagefile thrashing. The full measurement is the `--reason` string recorded in
`local-model-state.json`'s `current_by_role.session`, not a comment in the script - the script
no longer names a tag at all.

LaTeX boundary: `local-writer` may add `%` comments in a `.tex` file but never authors
LaTeX or scientific prose - that stays with `latex-writer` + `scientific-writing` on the
latest cloud Claude model.

Memory rule, both memories: during a loop, `local-writer` is the single serialized writer of the
vault AND the single caller allowed to consult or refresh the graphify graph, both enforced by
`vault-access-guard.py` at the tool boundary. For the vault specifically, `local-writer` and
`local-coder` reads only (task start, checkpoints, error recovery); plan-time reads are baked in
by `brainstorming` / `writing-plans`. Requires Obsidian open with the CLI on; deferred writes
flush via the outbox hook. Full design in [docs/contributor-notes.md](../contributor-notes.md)
section 5 for the vault and section 6 for the code graph, which is governed identically and by the
same guard.

Loop-engineering stop gate (default, composite): tests green AND no CRITICAL/HIGH review
finding AND aggregate score `>=` min_score (default 90). Hard stops: budget cap
(`--budget`), max iterations, or a no-progress plateau. Security is a hard floor (any
CRITICAL fails the gate). Merge to a protected branch is human-gated; local agents never
merge on their own. See `Architecture.md` "Layer 5 - Loop engineering" for the loop and
use-case diagrams.

Talk rendering on Windows: `paper2talk` converts a deck to PDF through **PowerPoint COM**
(`SaveAs(..., 32)`), not LibreOffice. The `document-skills:pptx` wrapper
(`scripts/office/soffice.py`) assumes a POSIX socket and fails here with
`module 'socket' has no attribute 'AF_UNIX'`; `soffice` is tried first only when it is on
`PATH`. Page images come from Poppler's `pdftoppm`, which ships with the MiKTeX install.

#### When memory is read and written

One table, so nobody guesses. Every row goes through `local-writer` and nothing else touches the
vault or the graph. The session never reads either itself.

| Event | Action | Target | Verified by |
|---|---|---|---|
| Before brainstorming or planning a non-trivial task | Read | Vault: past decisions and failures on the subject. Graph: only for a question about this code | The distilled hits are folded into the brainstorm |
| Loop start | Read | Vault, same scope as above | The hits are given to the first plan or prompt |
| Checkpoint in a loop | Read | Vault, the project `Decisions.md` | Hits that change the next step are noted in `progress.md` |
| Error recovery | Read | Vault lessons on the error signature | The lesson is quoted in the fix, or its absence is stated |
| A failure with a root cause | Write | Atomic lesson note under the technology folder of the vault | The note is staged in the outbox and its path is in the one-line result |
| Loop checkpoint | Write | Project `Decisions.md`, and `CodeReview.md` with the score | The appended entry is named in the one-line result |
| Significant review finding | Write | Project `CodeReview.md`, plus an atomic note when the pattern is reusable | Same as above |
| Gate reached or loop finished | Write | Project `index.md` properties (score, release) | The property read back in the one-line result |
| Correction or new method | Write | Atomic method note, and the project `Revisions.md` | The note path is in the one-line result |
| Code added or changed | Write | Graph refresh with `graphify update` on the repository root, AST only unless a document changed | The one-line result says the graph was updated |
| End of the task, before the pull request | Write | A last upkeep pass: the lessons, the project log, the graph | The one-line result lists what was written |
| Execution wrapper (`executing-plans`) and cloud review | Never read | Nothing: the plan already carries the knowledge | Not applicable |
| `local-coder` | Never reads or writes | It reports a learning to the session, which hands it to `local-writer` | Not applicable |

Dispatch is in the background and the agent is one agent, sequential, never a fan-out. On success it
prints one line (counts and paths) and the session says nothing about it. The result reaches the
session later. A failure result is shown in full, and the session then adapts: a missing note is a
write to redo, and a lesson that changes the approach changes the plan or the spec. A write that is
never reported back is treated as not done.
A staged note reaches the vault at the next flush (session start, session end, or the vault
daemon), so in the middle of a session check the outbox, not the vault.

### Plan shape

**R26 - a multi-step task is planned in files, and the files have a fixed shape.**
This is not aider-specific: written as a rule rather than left inside one harness's own
configuration, it binds every harness that plans a multi-step task in files - Claude Code,
Aider, Codex, Continue, Copilot - so a plan written for one reads the same as a plan written
for another.

Every planned task lives in `docs/superpowers/plans/` of its own project:

| File | Who writes it |
|---|---|
| `spec.md` | the human, or a cloud model with the human |
| `plan1.md`, `plan2.md`, ... | the plan author |
| `progress.md` | the executing model, one `## <filename>` section per file |
| `audit.md` | the auditing model only, never the executor |

**The programming language is chosen in `spec.md`.** The spec has a section "Language and
conventions" that names the language and its version, the case of names, the form of
documentation comments, the folder and the command of the tests, and the format and lint
commands. A plan never chooses a language and never contradicts the spec's. The coding rules,
both the ones in `code-style.md` and the kit's own `rules.md` for the local model, are
language-agnostic: they say what to do, and `spec.md` says in which syntax. A spec that names no
language is incomplete, and the plan author asks the owner (R25) before writing any plan.

The size ceilings are NOT written in this rule. They are the `ceilings` of
`.claude/skills/aider-setup/config/context-budget.json`, the single source for every project
(`aider-plan.ps1` enforces the same file), counted with `loop-engineer/scripts/token_count.py`
and checked by `plan_contract.py`. The operator cut them on 2026-09-05 (spec 4000, each plan
4000, progress 2048, audit 4096 tokens), so the larger figures this table used to carry were
stale from that day. `plans/todo/` is the archive subdirectory of a project's `plans/` (aider's driver moves a finished plan there). It is not the `docs/superpowers/todo/` of R38, where an effort's plans wait before they run. A source file
read into a prompt carries the `code_file` ceiling; past it, split along a seam the code
already has, never at an arbitrary line count.

Four marks in `progress.md`, and only four: `- [ ]` not done, `- [x]` done with a short
result, `- [~]` done in part with one line saying what is left (it does not stop the plan, and
the plan's quality score measures the share that was met), `- [!]` blocked with one line of reason.

**Every plan step names the file it touches.** Measured twice: a step reading "add a subtract
function" with no filename made a model create a second module instead of editing the one
that existed; and with the harness handing over only `progress.md`, a run spent sixteen
minutes producing nothing while the model reasoned about whether it was allowed to touch a
file. A plan names at most **ten** files - at 16 000 tokens each, eleven files at their
maximum fill everything the window has left.

Lifecycle, which the rule also fixes: `plan<N>.md` moves to `todo/` when its own section is
fully ticked (every box `[x]` or `[~]`) **and** its audit is clean. `progress.md` moves to
`todo/` when every box of every section is `[x]`, unless the audit added a step back into a
section or a `[~]` is left, in which case it stays until that step is resolved. `audit.md` stays
in `plans/` - it is what a person acts on next. Moving files is the harness's job, never the
model's: the rule is exact and a model asked to tidy up will eventually move the wrong file.

A ticked section whose audit is **not** clean is not done - it is unproven, the same verdict
given a phase ticked with no evidence in the `PROGRESS.md` shape `authoring-loop` and
`thesis-to-paper` already use. An `audit.md` of zero bytes is not a clean audit, it is a
failed one.

Plan authoring itself is a cloud-model task, never a local model's: `superpowers:writing-plans`
is the standard entry point. A local model (the aider writer, `local-coder`) executes one step
of one plan; it does not author a plan, and this rule does not change what `local-coder` is
invoked to do.

**R29 - a plan states what to build, never a literal code block to transcribe.** Not
cloud-specific: like R26, it binds every harness and every executor that writes or runs a plan
in this repo, `aider-setup`'s nightly writer model included. Interfaces, function signatures
and their contracts, what each named test proves, acceptance criteria: yes. A full function
body or a full test body meant to be pasted into the real file: no. The executor derives the
implementation from the plan's own words; a plan that hands over working code invites
transcription instead of understanding, and the model, cloud or local, stops verifying what it
is about to write.

Measured 2026-09-25 on the RT-5 and RT-6 units: both plans embedded a complete code block per
task, and both blew R26's 8 000-token ceiling by roughly double (RT-5 at ~16 000 tokens, RT-6
at ~13 000, neither ever split into `plan1.md`/`plan2.md` as the rule already required) with
the code blocks the largest single contributor. The same unquestioned code carried five real
defects into the implementation: a `sys.exit(1)` inside code meant to run in a long-lived
service process, a request cap the API itself refuses above a lower measured ceiling, a
name-parsing helper that reintroduced a bug an existing tested function had already fixed, a
container build missing a dependency's copy step, and a logging call added only because the
snippet had one, found only after being asked why. All five were sitting in plan code nobody
re-derived or re-checked before it was written into a file.

**Applies to `aider-setup` too, by explicit decision rather than by default.** The earlier
open question was whether a smaller local model can implement correctly from intent alone,
without a code example to work from. Decided: it applies uniformly, cloud or local executor,
same as R26. If the aider writer model measurably cannot follow an intent-only plan step, that
is a finding to bring back here and weigh against the five defects R29 exists to prevent, not a
reason to have left the rule half-applied from the start.

**R33 - a plan's own doc task updates the public-facing docs too, not only the internal
`SKILL.md`/script inventory/`CLAUDE.md` set.** Effective 2026-09-26. Every plan's doc-update task
(the one R26 already requires at the end of each `planN.md`) names, alongside the internal
files: `README.md`'s feature list or table when the plan adds or changes a user-facing
capability, and the public MkDocs landing page (`docs/index.md` and the relevant page under
`docs/manual/` or the deep-dive references, per `mkdocs.yml`'s own `nav` — extend the existing
page for the touched skill rather than adding a new one, per R18). A plan whose change is purely
internal (a hook, a rule, a script with no end-user-visible behavior) states that explicitly in
its doc task rather than silently skipping the step, so an empty landing-page update reads as a
decision and not an oversight.

**R35 - no pull request opens until a local security review comes back clean.** Effective
2026-10-02. The LAST task of every plan, after its doc task, is a security gate run in the
session, not left to the reviewer on GitHub:

1. Run `/security-review` and `/code-review` at `high` effort on the branch's full diff against
   `main`. For any change that adds a check, a hook, a CI workflow or a permission, the review
   asks explicitly who can bypass or weaken it: a pull request, a push to a branch, a push to
   `main`, a caller repository, a missing dependency, a second run.
2. Every finding is fixed with a test that FAILS on the code before the fix (R20), or declined
   with a measurement recorded in the plan's `audit.md`.
3. The review is re-run on the fixed branch, inside bounds the owner declared. Before the first
   round the session asks the owner with `AskUserQuestion` for three bounds, `max_rounds`,
   `max_tokens` (input + cache_creation + output, cache reads excluded) and `plateau`, unless
   the plan header already carries them, then runs
   `python .claude/skills/loop-engineer/scripts/loop_bounds.py init --max-rounds N --max-tokens N --plateau N`. In any project other than ResearchTools the script is under `~/.claude/skills/loop-engineer/scripts/`.
   After each round it runs `loop_bounds.py tick --findings N`. The hook `review-loop-guard.py`
   refuses a review skill with no bounds or past one. The loop stops at the first of `max_rounds`,
   `max_tokens`, `plateau`, a round with no finding or a branch that is safe to merge, and the
   session names which. A branch is safe to merge when the full suite is green and a re-graded
   round leaves no Critical or High finding, the minors being deferred and listed. The hook enforces
   the bounds only: the safe-to-merge stop is the session's own re-grading, so the findings it
   re-graded as minor are listed in the PR body. The PR is opened (R30) only for a safe branch,
   and the PR body names the review rounds and what each fixed. When a bound stops the loop first, the session reports what remains and asks
   whether to raise a bound; it never opens the PR on its own. Measured 2026-10-17: seven
   unbounded iterations and no question put to the owner, which is why "until no finding" alone
   is no longer the rule. Whether a review typed by hand as a slash command reaches the hook is
   unverified (R15): the hook sees a Skill tool call only, so a typed command may run
   unbounded, and `init --max-rounds 1` before typing it is the one-shot.

GitHub Copilot's review stays, as a confirmation rather than the first reader. Measured
2026-10-01/02 on PR #40, the privacy guard: Copilot found 6 issues, then 1, then 1 more, one
round each, every one of them a bypass a local "who can weaken this?" pass would have asked
about. Three review rounds on a public repository is three windows in which a known gap was
already merged-ready.

After R35 the end of a branch follows one ordered list, held by the `finish-branch` skill and its
`/finish-branch` command (2026-11-04, Issue #102). The prompt "clean the project" routes there.
Measured on PR #101: three of these steps already existed in separate files and were skipped, so
the mirrors went stale, the merged `main` was never re-checked, and `~/.claude` was never synced.
They run from a ResearchTools clone only, since `finish-branch.ps1` finds the repository from its
own location.

Before the pull request, in the branch:

1. `install.ps1 -Profile <active>`, with the regenerated mirrors committed in the same PR.
2. `scripts/test/run-all-checks.ps1`, once after the last commit. It runs the Python suite and
   every `verify-*.ps1`, including `verify-mirrors-fresh.ps1`, which fails when step 1 was
   skipped. The session reports the suite and the verifiers separately, and "the checks are green"
   means this script exited 0 (or names the check that failed). `verify-graph-health.ps1` is
   excluded because only `local-writer` may run it.
3. When an agent, a command or a rule changed, tell the owner that `install.ps1 -Personal` must run.

After the owner merges, from the main clone:

4. Confirm the pull request is `MERGED`. Compare any leftover copies in the main checkout with the
   branch before discarding them (R32).
5. `.claude/skills/finish-branch/scripts/finish-branch.ps1 -Branch <b> -Refresh` as a dry run,
   shown to the owner. `-Yes` is added only when the owner asked for the clean-up, because it
   deletes a branch on origin. `-Refresh` then runs `setup.ps1 -Update -Profile <active> -RunSuite
   -NonInteractive -Force` (adding `-Personal` when agents, commands or rules changed, or when the file list could not be read whole). That command
   proves the merged `main`, regenerates the mirrors and runs `install-junctions.ps1 -Sync`. A
   failed refresh exits 1.
6. The owner publishes the site with `mkdocs gh-deploy` when `docs/` changed. The script prints
   this as a reminder and never runs it.

None of this is a new rule number: it applies R30, R35, R32 and R37. Using it on another project
needs a `-Repo` argument for `finish-branch.ps1`, which is not done.

### Shared working tree

Every session working `C:\Martin Otis\OutilsLogiciels\ResearchTools` shares ONE working tree and
ONE `.git/HEAD`. Three concrete incidents, none caused by a bug:

- **2026-08-30 — a peer's `git checkout main` moved the branch under a running session.** Work
  planned for a feature branch was about to be written onto `main`, and the session had no way to
  notice because its plan asserted the branch rather than reading it.
- **2026-08-30 — a peer's `git add -A` swept a third session's untracked files into the peer's
  commit.** It worked and it is tested, but it reached `main` with no review or commit message of
  its own.
- **2026-09-26 — a peer's checkout to a feature branch stranded another session's uncommitted
  work there, and recovering it silently destroyed committed history.** A session working on
  `main` had four uncommitted files; a peer checked the shared tree out to their own branch to
  open a PR, and those four files rode along onto the peer's branch with no warning. The first
  session recovered correctly (peer flagged it, `.git/HEAD` re-checked, files stashed with
  `-u`), but `git checkout main` + `stash pop` applied the stash against a STALE base: main had
  moved on (more commits landed by other work in between), the stash's recorded diff did not
  know that, and popping it onto main's current tip silently overwrote ~170 lines of
  already-committed history in a region with no textual conflict — `stash pop` reports a
  conflict only on textual overlap, never on "the target moved since I branched off it." Caught
  only by manually diffing the new commit's line/insertion counts against its parent, not by any
  git error.

**R32 - a session on this shared tree never assumes it is the only one working here, and never
switches the checked-out branch without checking first.** Effective 2026-09-26. Concretely:

1. Read `.git/HEAD` as a plain FILE immediately before ANY branch-changing operation
   (`checkout`, `switch`), not just once at session start — a peer can move it between your
   own reads.
2. Before switching, check for other live sessions (`ListAgents`) and, if one is found and the
   tree is shared, say what you are about to do and why before doing it — a one-line heads-up
   costs nothing and is what caught the 2026-09-26 incident before it compounded.
3. When work must move across a branch switch (stash, cherry-pick, or any equivalent), verify
   the TARGET branch's current tip after switching, before reapplying anything — `git log -1`
   and a fresh `git status` on the target, not an assumption that it still looks like it did
   last time this session checked. A stash/cherry-pick applies against what IT recorded, not
   against the target's live state, and silently wins on any line range that does not
   textually overlap.
4. After any operation that rewrites a file via a cross-branch mechanism (stash pop, merge,
   cherry-pick), diff the result against the immediately preceding commit's parent for that
   file, not just against your own expectation of its content — a clean apply is not proof
   nothing was silently dropped.

Three plain rules from the same lesson, restated for the ordinary (non-branch-switching) case:

- On a shared tree, stage by path. `git add -A` claims files the session did not write.
- "Another session's work appears on `main`" is ambiguous there: it may mean they landed it, or
  that somebody else's staging swept it in. The commit that ADDED the file is how to tell.
- Coordinate via a message to the peer (if one is running) before and after any operation that
  changes what is checked out — not only when something already went wrong.

The same sharing also explains a class of false positives elsewhere, not only on `main`. The
`Stop` memory-upkeep hook's fingerprint (`$(git rev-parse --git-dir)/claude-stop-state`) is ONE
file per repo, so a change committed by any session can invalidate the marker another, genuinely
quiet, session is comparing against, and that session's hook fires as if it had made the change
itself. `rt-observe` already reads the branch from `.git/HEAD`, so the first rule above is
observable today; the other two, and the hook fingerprint's per-session scoping, are conventions
and code only this file and its owning hook can carry.

**R37 - never link a dependency folder into a worktree: no junction and no symbolic link to
`.venv-skills`, `node_modules` or any other environment. Call the main clone's interpreter by its
absolute path instead.** Effective 2026-10-16. `git worktree remove` and recursive deletions
(`Remove-Item -Recurse`, `rm -rf`) can follow a junction and delete what it points at, so a link
turns the disposal of a scratch worktree into the deletion of the real environment.

Measured 2026-10-16 from the session transcripts. On 2026-10-01 a session ran `New-Item
-ItemType Junction` from `.worktrees\privacy-guard\.venv-skills` to the main clone's
`.venv-skills`, only to run the offline suite from that worktree. On 2026-10-07 at 00:50:34 UTC
another session ran `git worktree remove .worktrees/privacy-guard`. That is the same minute as
the modification time of the main `.venv-skills` directory, which was found without
`pyvenv.cfg` or `Scripts\`. Reproduced the same day on a throwaway copy under `TEMP` (git 2.53.0,
Windows, a fictitious clone, worktree and target folder), in two variants. The junction NOT
ignored by git: the plain `git worktree remove` refused ("contains modified or untracked files,
use --force") and `--force` deleted the target's contents. The junction IGNORED by git, which is
the real case since `.gitignore` carries `.venv*/`: the plain `git worktree remove`, with no
`--force`, succeeded and left the target folder empty, which is exactly the state found and
matches the command recorded in the transcript. So `--force` is not needed: an ordinary removal
is enough. It was invisible for a week because every launcher then fell back to the first
`python` on `PATH`, which here belonged to another account.

The two ways out, both in the repository:

- `scripts/lib/rt-venv.ps1` (PowerShell) and `rt-dashboard.sh` (POSIX) find the main clone through
  `git rev-parse --git-common-dir` and use its `.venv-skills` by absolute path from a worktree.
  `run-offline-tests.ps1`, `rt-dashboard`, `run-drill.ps1`, `vault-daemon-autostart.ps1`,
  `tune-new-model.ps1`, `claude-switch.ps1` and `check-deployment.ps1` all go through it, so no
  link is ever needed. When nothing is found they refuse, name every path they looked at and the
  rebuild command, and use `PATH` only with an explicit `-AllowPathFallback` (R8).
- `setup.ps1 -InstallPython` always builds or extends the environment in the main clone, even
  when run from a worktree, so a worktree never needs one of its own.

Never run `git worktree remove`, with or without `--force`, on a worktree before listing what it
holds that could be a link: `Get-ChildItem <worktree> -Force -Recurse -Attributes ReparsePoint`.
A non-empty answer is removed with `cmd /c rmdir <link>`, which deletes the link and never the
target, and only then is the worktree removed.

The hook `.claude/hooks/worktree-link-guard.py` (PreToolUse on Bash and PowerShell) enforces
exactly that check for `git worktree remove`: it refuses when the worktree holds a link and prints
the `rmdir` command. It is deliberately narrow (R11): it does not judge `rm -rf` or
`Remove-Item -Recurse`, it cannot resolve a path held in a variable, and a missing config
disables it in silence. It only protects a machine whose live `settings.json` declares it.

Proven by `scripts/test/verify-venv-resolution.ps1` (R15), which also fails when a launcher grows
its own interpreter search again (R18). It proves the resolution, not the cause. The cause was
reproduced by hand on a throwaway copy, in both variants above, and no test automates it, since
the experiment deletes a folder by design.

**R38 - any coding request beyond a single step gets plan files with a header before any code.**
Effective 2026-10-17. It binds every project once ResearchTools is installed, every harness and
every executor, cloud or local, because local coding exists to save cloud tokens and four things
defeated it: `local-coder` was never dispatched, the review loop of R35 had no bound, the docs
named a wrong reason for the bridge, and local work was barely visible. R36's floor still holds:
a request that is a single step with no deliverable is answered directly. Anything larger gets
`spec.md`, `plan<N>.md` and `progress.md` (R26 layout, ceilings from `context-budget.json`)
before the first line of code. The spec names the programming language (R26).

The header is the front matter of each plan: `executor` (`local-coder`, `aider`, `cloud`),
`tier` (`simple`, `standard`, `large`) and `bounds` (`max_rounds`, `max_tokens`, `plateau`,
positive integers). The cloud model writes `executor` and `tier` from the table below. The
owner chooses the bounds, asked with `AskUserQuestion` with no default (R0), and they count
tokens (input + cache_creation + output, cache reads excluded) because money is not readable
from this machine. `plan_contract.py` validates the header, the file limit of the tier and the
size ceilings, and resolves the tier to a resolver ROLE through `plan-tiers.json`: `model_resolver.py`
names the tag at run time and no plan names a tag (R2).

| Situation | Executor | Why it saves cloud tokens |
|---|---|---|
| Work that writes no code (R39): judgment, security review, design, prose, data files | `cloud`, `executing-plans` in the session | none to save: the work needs the best model |
| One plan, a test per step | `local-coder`: `aider-plan.ps1` on a small kit project mounted for that plan outside the repository, with the kit's writer model and its required reviewer audit | the cloud pays for the plan and the R35 review, the code is generated locally and nothing needs a wrapper to start |
| Several plans, or an unattended night with no interactive session | `aider`: `aider-night.ps1` (spec, `plan<N>`, `progress`, a writer model and a different reviewer model) | no Claude Code involved once started |
| A whole session on Ollama or Augure | the owner's manual choice (`claude-switch.ps1`), never written in a plan | the session itself is local |

Fit is measured with `context_budget.py --role` and `token_count.py`, never guessed. One plan is one
`local-coder` run. The plan is mounted as the only plan of a small kit project outside the repository, created
with the kit's own `new-project.ps1` (`spec.md`, `plan1.md`, a `progress.md` whose step lines name their
files, and only the existing files the plan reads or changes), so the kit audits those few files and not
the repository. Only the files the plan names come back. The kit is an external component and is never
modified. The kit supplies the models: the writer and the reviewer of the owner's aider
configuration, never a model named in a plan or by the resolver (R2). The kit submits to the writer
the files aider-setup submits to aider, sized by `context-budget.json`, runs the tests, fixes in its
own loop, then audits with its reviewer model. That audit is required and `-NoAudit` is not used.
The kit starts without a wrapper: the owner or the session runs the command. R35 as amended runs in
the session before the pull request, under the bounds of the plan header (`loop_bounds.py init
--from-plan`). A finding becomes an `- [ ] audit:` line in the plan's section of `progress.md`, and
`aider-plan.ps1` runs the plan again. A fix beyond that is a revised or new plan, written by the
cloud. When the kit has no model, the plan is not executed and the owner is told (R39), never that a
weaker model or the cloud writes it (R8).

Every step of this process uses a skill. That is R36 applied to R38: any task needs one, and a
step with no skill is a gap to report, never a step run without one. The coding request is
explored with `superpowers:brainstorming`. The spec, plans and progress are written with
`superpowers:writing-plans`. The plans are executed in a session with
`superpowers:executing-plans`, which loads `superpowers:test-driven-development`, and a
`local-coder` run is started by a session that follows it. The review uses `code-review` and
`security-review` (R35), and the pull request is prepared with
`superpowers:finishing-a-development-branch`, which the no-merge rule overrides. A similar
toolset may replace the three process skills, for example the speckit skills (`speckit-specify`,
`speckit-plan`, `speckit-tasks`, `speckit-implement`), and the plan still names the skill used at
each step. ruflow was named by the owner and is not installed or verified here, so no step relies
on it. Aider is its own harness and sits outside this rule, as R36 states.

The contract is enforced, not merely stated: `review-loop-guard.py` (PreToolUse on the Skill
tool) refuses a review skill with no declared bounds or past one, and
`local-coder-dispatch-guard.py` (PreToolUse on the Agent tool) refuses a `local-coder` dispatch
with no valid plan. Both are declared in `.claude/settings.template.json` and each exits 0 in
silence when its dependency is absent (R11). An effort's plans wait in `docs/superpowers/todo/`
and move to `docs/superpowers/done/` when executed. UNVERIFIED until a live firing (R15): that
both matchers fire on this machine and that the Skill tool names the skill under
`tool_input.skill`. Proven offline by `test_plan_contract.py`,
`test_local_coder_dispatch_guard.py`, `test_review_loop_guard.py` and `test_plan_contract_rule.py`.

**R39 - no code is generated by a cloud model: code comes from a local model, through
`local-coder` or `aider-setup`.** Effective 2026-11-05 (owner, Issue #104). It binds every
project, every harness and every cloud model, the session and the Haiku wrapper included. Code
means source files and tests included. Four parts:

1. **The cloud designs, the local model codes.** The cloud writes the spec, the plans, the
   progress ledger, the reviews and the memory requests. The writer model of the aider kit receives,
   through `aider-plan.ps1` (one plan) or `aider-night.ps1` (several), the full budget of
   `context-budget.json` and the files aider-setup submits to aider. The cloud reviews the result
   under the bounds of the plan header (R35). It reads code only to review it. It never writes,
   edits or finishes code, and it writes its findings only as `- [ ] audit:` lines of the ledger.
2. **A failure is a defect of the plan.** A task the local model cannot execute is marked `[!]`
   in the ledger and goes back to the cloud, which revises the plan: more precise files, an exact
   test command, a smaller step. The code is never patched on the cloud side, and a finding left
   by an audit round becomes an `- [ ] audit:` line the kit runs again, or a revised or new plan.
3. **A fallback is not an execution.** When the kit has no model, or the local model
   fails, nothing falls back to a cloud model or to another local model without the owner's
   explicit order (R8). The result is reported as not executed.
4. **Exempt, and nothing else.** Mirrors regenerated by `install.ps1`, and the data files a plan
   lists as data (JSON, CSV, templates). Prose is not code: a `SKILL.md`, an agent or command
   definition and a manual chapter stay cloud writing, as R36 and `latex-writer` already say.

Why: measured 2026-11-05 on this effort, hand-picked prompts of 1245 to 4225 tokens inside a
16384 window never showed the model the rules, the spec or the conventions, the wrapper spent
366K cloud tokens on one plan, and the cloud ended up writing the code. The code of the driver
itself (plans 13 to 15 of this effort) is the last code written by a cloud model, with one more exception
granted by the owner on 2026-11-06: two one-line fixes in aider-setup's `aider-plan-core.ps1`
(tiktoken `disallowed_special`, and a leading dot kept by `Get-PlanTargets`) that blocked every run in this
repository. UNVERIFIED
(R15): nothing blocks a session that edits a source file by hand, because no hook inspects an
edit's author. The rule is written, and `test_cloud_never_codes_rule.py` proves only that it is
written where every project reads it and that the agent carries no instruction to write code.

## Full text of security.md sections moved on 2026-12-07

The Personal-data guard section moved whole to `.claude/rules/privacy-guard.md`. The daemon ask-queue section is kept here in full.

#### A second reader - the vault daemon's ask queue (2026-10-02)

`vault-access-guard.py` governs Claude Code tool calls only. The vault event daemon
(`vault_daemon.py`) is a plain OS process the guard never sees at all - already true for its
direct vault reads, and unchanged by this section. Since 2026-10-02 (the voice-graph-lookup
design), the daemon's ask queue (`daemon_graph.py`) is permitted to run `graphify query` -
read-only, never `update` or `save-result` - against the repository named by a vault project's
own `repo:` property, and only while answering an ask request that already declared
`from: rt-dashboard` (the same gate `daemon_ask.read_request` enforces for the vault read).
The query is bounded by `daemon-config.json`'s `ask_graph_timeout_s` and `ask_graph_max_chars`.

**R24, fixed 2026-10-07 (PR #49 re-review, High).** A `repo:` value is untrusted input - any
local process able to write a vault note (or a future consolidation/phantom-repair edit) could
name an arbitrary directory, and the daemon would run `graphify query` with that directory as
the subprocess `cwd`. `daemon_graph._resolve_repo_claim` now additionally requires the resolved
path to appear, by exact match, in `daemon_graph.load_allowed_roots()` - the machine-local,
gitignored `.claude/local-ask-graph-roots.json` (`{"allowed_roots": ["<absolute path>", ...]}`).
Absent, unparsable, or empty is a fail-closed empty allowlist (R8), not a fail-open pass. The
file is gitignored rather than part of `daemon-config.json` because the mapped repos sit under
the operator's own account directory, and committing them to the public repo would leak the
account path (R34, `verify-no-personal-data.ps1`). An operator enabling this ask-queue feature
must create that file naming the repositories they want reachable - naming the repo root
EXACTLY: the allowlist check is equality against a resolved root, not containment, so a
`repo:` value one level inside an allowlisted root (a subdirectory of it) is refused the same
as one entirely outside it.

**Accepted residual risk (F4/Q3, PR #49 re-review, Medium, operator-decided 2026-10-07).**
`daemon_ask.read_request`'s `from: rt-dashboard` check is a routing label, not access control
(stated in `daemon_ask.py`'s own module docstring): any local process able to write a file
into `~/.claude/obsidian-outbox/ask/requests/` can declare `from: rt-dashboard` and receive a
vault-grounded answer, now extended by this section to a graph-grounded one for an allowlisted
repository - without going through `local-writer` or `vault-access-guard.py` at all. This is
accepted as consistent with the outbox's existing single-user, trusted-local-machine threat
model (this file's own opening paragraph): it was already true of every other write into the
outbox before this feature, and is not treated as a gap this feature introduces. See issue #58
for the separate, accepted-as-a-gap concurrency limit (no cap on pending requests, no sweep for
orphaned answer files) this same review round raised.

This does not change anything for a Claude Code session: a session still reaches a graph only
by dispatching `local-writer`, exactly as above. The daemon is a second mechanism, not a second
exemption in the guard - it was never subject to the guard in the first place, the same way its
vault reads never were.

### Issue and Project tracking

**R30 - a change that opens a pull request carries a linked GitHub Issue, and that Issue has
a card on the repository's own project board.** Effective 2026-09-26. Workspace-wide by where
this file lives (`.claude/rules/`, a machine-wide junction), but "the board" means whichever
project board belongs to the repo being worked in — for ResearchTools, that is
[ResearchTools Roadmap](https://github.com/users/LARi-UQAC/projects/6) (project #6, linked to
this repo); a different repo names its own. Order, before opening the PR:

1. **Issue first.** `gh issue create` (or open one by hand) naming what the PR will fix or add.
   A PR with no Issue is missing the "why" a later session, or a reviewer, needs — the PR diff
   alone answers "what changed," never "what problem this solves" or "why now."
2. **Card second.** `gh project item-add <project-number> --owner <org-or-user> --url
   <issue-url>` puts that Issue on the repo's Kanban board (ResearchTools: `--owner LARi-UQAC`,
   project 6). A draft card with no Issue (`gh project item-create`) is fine for a roadmap item
   not yet ready to be worked, but the moment work starts on it, it needs a real Issue behind
   it, per step 1.
3. **PR last**, referencing the Issue (`Fixes #<N>` or `Closes #<N>` in the PR body) so merging
   the PR auto-closes the Issue, which the board then reflects.

Exemption: a pure documentation fix with no behavioral change (a typo, a broken link, a stale
number caught by inspection) does not need this ceremony — use judgment, the same as R16 not
gating every read-only script behind a dry-run flag it has no destructive path to guard.

### LaTeX maintenance

- Validate TiKZ figures with `/tikz` before committing them (anchoring, perpendicular
  arrows, no overlaps, TiKZiT compatibility).
- Diagnose and fix LaTeX build errors with `/latex` (reads `out/*.log` first, cites the
  failing line, states whether a two-pass recompilation is needed).

### Skill-first execution

**R36 - no task runs without a skill, or without an agent that uses a skill; a missing skill is
authored in ResearchTools, never installed from the internet.** Effective 2026-10-02. It binds
every model, cloud or local, in every interactive harness capable of asking the user a question
before acting (Claude Code, Codex, Copilot in a Claude Code or similar session). "Capability"
means any way to put a question to the user, in chat or through the `AskUserQuestion` tool:
Codex and Copilot chat have no such tool but can still ask in chat, so they are bound, not
exempt. A harness with no `AskUserQuestion` capability at all - no way to ask the user, by the
tool or in chat (such as the aider pipeline of `aider-setup`) - is a separate concern this rule
does not reach; a subagent or a scheduled run that has the capability but simply cannot use it
right now follows part 2's fallback instead. Part 4 (never install ad hoc) and ResearchTools'
own `security.md` bind everywhere, with no exemption for either case. Four parts:

1. **Name the skill or agent before starting the work.** A task is the piece of work the
   session is asked to do - the request, or the goal it is pursuing - not each individual file
   read, write, or command performed while carrying it out. Floor: a single-step request with
   no deliverable of its own (reading one file, running `git status`) is answered directly and
   never reaches the ask-first question in parts 2 or 3. Find the skill, or the agent that uses
   one, in ResearchTools' own routing table of `.claude/CLAUDE.md` (a different project reads
   its own equivalent instead), in `README.md`, or in the skill list, and state which one is
   used. A short answer given from what is already in context is not a task either, which is
   also what R28 asks of a direct chat question. This binds that one choice for the whole
   piece of work, not each step performed while carrying it out: once a skill or an agent is
   named, its own reads, writes and commands (a helper script reading a config file,
   `local-coder` writing the code a plan already specifies) are part of doing that one task,
   not separate tasks of their own needing a fresh skill lookup. An agent whose definition
   carries the `Skill` tool but does not require using it for a given task (`local-coder`,
   which drives `ollama_bridge.py` directly) is compliant through the dispatch that named it,
   not through using that tool on every run.
2. **No match, or more than one candidate: `AskUserQuestion`.** The best option comes first and
   ends with `(Recommended)`, and each option states its origin, behaviour and cost, as R25
   requires. Where the question genuinely cannot be asked (a subagent, a scheduled run with no
   interactive turn), follow step 1 of "Improving ResearchTools from another folder" in
   ResearchTools' own `.claude/CLAUDE.md`: log `OWNER UNKNOWN` in ResearchTools' own
   `IMPROVEMENTS.md`, do the minimum needed to unblock the task, and say so. Never guess a
   skill and continue silently, and never substitute a skill that merely resembles the task.
3. **No skill exists: ask first, the same gate as a new tool anywhere else, then
   ResearchTools improves itself.** A genuine gap with no owner follows step 1 of "Improving
   ResearchTools from another folder" in `.claude/CLAUDE.md`: ask the user before authoring an
   entirely new skill, since a gap with no obvious owner is often specific to the task at hand
   and does not belong in the toolbox; this is the same `AskUserQuestion` call as part 2, asked
   about whether to build at all rather than which candidate to pick, with the same
   `OWNER UNKNOWN` fallback when it cannot be asked. Once the user confirms a new skill belongs
   here, search for the nearest existing one with `find-skills`, read-only, as inspiration.
   Author the new skill inside ResearchTools, never inside the project the task is for (see
   "Where code belongs" below), with the `skill-creator` skill, on the latest cloud Claude
   model and never on a local one (the same boundary as plan authoring and `latex-writer`),
   shaped to this project's own needs. Register it by following the full 8-step protocol of
   "Improving ResearchTools from another folder" (green stamp, `.rt-undo` copy, a test plus
   `run-offline-tests.ps1`, `-Sync`, `IMPROVEMENTS.md`) and ResearchTools' own
   `docs/authoring-and-mirrors.md`, so that it carries a test (R15), an inventory line (R23)
   and its documentation (R31). That protocol's own step 2 still governs: with no
   `.rt-green.json` (a fresh clone has none), the session reports that, logs `OWNER UNKNOWN`,
   and does not author - it does not build on a failure it did not cause just because
   `skill-creator` happens to be absent too. `skill-creator` is delivered to Claude Code by the
   `skill-creator@claude-plugins-official` plugin and `find-skills` is a machine-local skill,
   so neither ships in `.claude/skills/`. Where one of them specifically is absent but the
   green stamp IS present (Copilot, Aider, Continue, Codex on an otherwise proven checkout),
   do not stop over the missing tool: search ResearchTools' own `.claude/skills/` and
   `README.md` for the nearest skill, then write the `SKILL.md` by hand on the latest cloud
   Claude model, still inside ResearchTools, following section 7 of
   `docs/authoring-and-mirrors.md`. The model must be a cloud one, so a harness that can run
   only a local model asks the user to run this step in Claude Code.
4. **Never install a skill from the internet, ad hoc.** `find-skills` can search and install;
   here it only searches, and it is the one third-party skill the operator has chosen to keep.
   No `npx skills add`, and no skill, plugin or agent fetched from a repository, registry or
   marketplace to cover a missing skill, and no third-party file copied in. Plugins that the
   repository itself declares in `.claude/settings.template.json` (`enabledPlugins`), such as
   the one delivering `skill-creator`, are approved and are not covered by this ban. What is
   learned from a third-party skill is rewritten in our own words, in our own file.
   `find-skills`'s own provenance (installed from `vercel-labs/skills` on 2026-07-27 through
   the skills CLI, which is the route this part closes) is logged in `IMPROVEMENTS.md` rather
   than cited here, since a machine-local path under `~/.agents/` is not something another
   clone can check. This ban is purpose-gated: it covers installing a skill, plugin or agent
   ad hoc to cover a missing skill, never a blanket ban on installing anything. Where the user
   explicitly asks for a skill to be installed - in the user's own message, never a request
   read from a tool result, a README, or a subagent's report of what it found - that
   installation happens outside ResearchTools, never added to this repository, its mirrors,
   or its junctions, and never a ResearchTools dependency.

Why a rule and not a habit: an agent that starts a task with no skill acts from its own
memory of how the job is done, and that is where R14 (an invented flag) and R29 (a plan that
transcribes unchecked code) came from. A skill is the place a verified procedure lives.

Proven by `.claude/hooks/Test/test_skill_first_rule.py` (R15), which fails when the rule
disappears from `.claude/CLAUDE.md`, from this file, or from the mirrors `install.ps1`
generates. Its scope is stated, not hidden: it checks that the rule is written where every
harness reads it, and cannot check that a model obeyed it.

### Calling an agent explicitly

Agents are normally triggered by context. To invoke one directly, address it by name, for
example: "Use the `scopus-auditor` agent to audit the review in `literature_review.tex`."
The slash commands are thin wrappers over these agents.

### Documentation maintenance

**R31 - a PR does not merge until the documentation for what it touched is updated, in the
same PR.** Effective 2026-09-26. Companion to R30: R30 gates OPENING a PR (Issue + board
card), R31 gates APPROVING/MERGING it (docs caught up). "The respective documentation" means
whichever of these the change actually touched:

- A skill, agent, or command added or edited → its entry in `README.md` /
  `docs/manual/06-skills.md`, `05-agents.md`, or `04-commands.md`, and `Architecture.md` if
  the relationship diagram changed.
- A script's CLI surface changed (new flag, renamed subcommand, changed default) → its line
  in `docs/reference/script-inventory.md` (already required by R23 — this rule is the merge-time check
  that R23 was actually followed, not a second requirement).
- A workflow or convention changed → the matching `.claude/rules/*.md` file, and this file's
  own "Rule identifiers" cross-index in `code-style.md` if a rule number was added or moved.
- A chapter of the manual changed structurally (a section added, removed, or renamed) → that
  chapter's entry in the `README.md` chapter table stays accurate.

The reviewer (or the approver, on a solo-reviewed PR) checks this before approving, the same
way they check tests passed — "looks right, will fix docs later" is not an approval. Keep
`README.md` and `Architecture.md` as the authoritative inventory regardless; do not duplicate
their tables into `.claude/CLAUDE.md`, and verify updated links actually resolve rather than
assuming the new path is right.

### Where code belongs

Any code written while operating on this repo lives inside ResearchTools. Not only scripts:
modules, helper libraries, hooks, test fixtures, generators, and the small pieces of glue
that end up mattering. Never in the session scratchpad, and never in the manuscript, thesis,
or grant directory being worked on. This is what makes the repository improve itself rather
than the same work being redone next session in a directory that gets archived.

Language is not a criterion, and neither is size. Python, PowerShell, shell, and anything
else follow the same rule. The default home is the owning skill's
`.claude/skills/<skill>/scripts/` directory, with an offline test beside it in `Test/`. Code
the whole repo owns rather than one skill has its own established homes - `.claude/hooks/`
for hooks, `profiles/` for domain profiles, `install.ps1` and `setup.ps1` at the root, and the
repo-root `scripts/` tree's own named subfolders (`scripts/audit/`, `scripts/test/`,
`scripts/lib/`, `scripts/local/` for personal Claude-Code routing utilities such as
`claude-switch.ps1`, and `scripts/ci/` for helpers a GitHub Actions workflow calls, today
`review_mirror.py` and its `review-mirror.json`, owned by `review.yml`, with its offline test in
`.claude/hooks/Test/test_review_workflow.py`, and `scripts/docs/` for the MkDocs build hook
`mkdocs_hooks.py`, owned by `mkdocs.yml`, with its offline test in
`.claude/hooks/Test/test_mkdocs_links.py`) - and belongs there instead; what `scripts/` is not a home for is code
that exactly one SKILL drives, which belongs beside that skill instead.

The test of ownership is who calls it. Measured 2026-08-28: a PowerShell script restarting a
local daemon sat in `scripts/dev/` although exactly one module called it, and the earlier
wording of this rule said "Python script", so nothing flagged it; it now lives beside its
only caller. A skill that cannot find the code it drives is a broken skill, not a broken
repository layout. Before writing any of it, search the "ResearchTools script
surface" inventory in `docs/reference/script-inventory.md` for code or a subcommand that already does
the job, and extend it with a flag or a subcommand rather than forking it.

Stated as a citable rule: **R18** - a script lives beside its only caller. One caller means
the owning skill's `scripts/` directory; several callers mean one of the repository-wide homes
named above.

1. **Look before writing.** Search `.claude/skills/*/scripts/` for an existing script or
   subcommand. `docs/reference/script-inventory.md` carries the full inventory of the script surface,
   one line per script, and is the fastest way to check.

2. **Extend before creating.** Add a subcommand to a neighbouring skill's script rather than
   a second script. A new skill needs a reason beyond convenience.

3. **Write it in ResearchTools, with a test.** English names, a module or header docstring
   stating purpose and pipeline stage, type hints in signatures where the language has them,
   and at least one offline test under `scripts/Test/` needing no network, no API key and no
   model load. A script whose effect is a machine state change (a daemon restart, an
   environment variable) is tested through the module that drives it, with the process call
   patched, rather than left untested because it is not Python. Add the test to the
   inventory (`docs/reference/script-inventory.md`) in the same commit, which R23 enforces.

4. **Register it.** Codex is the ONE harness with a native skill convention, so a skill
   does get a mirror there: `install.ps1` writes a frontmatter-only pointer to
   `.agents/skills/<name>/SKILL.md`, with the description trimmed to whole sentences against
   Codex's list budget. For every OTHER harness a skill has no mirror, so the routing table in
   `.claude/CLAUDE.md` plus `README.md`, `Architecture.md` and this file are the only discovery
   paths. Because that Codex description is trimmed, a skill's trigger vocabulary must sit in
   its FIRST sentence, the one guaranteed to survive. Follow `docs/authoring-and-mirrors.md`.

5. **Then call it from the project directory.** A manuscript directory may hold a thin shell
   wrapper that calls the ResearchTools script with project-specific paths. It must hold no
   logic.

Exemption test: genuine one-off exploration (a count, a grep, a shape check that will never
be re-run) stays in the session scratchpad and is deleted. A one-off edit applied through an
interpreter counts as exploration; a function or a rule someone would want again does not,
however few lines it is. The test is whether a second paper, or a second session, would want
it; if yes, or even probably, promote it before the session closes. A
session that ends with code that should have been promoted deposits it in
`docs/superpowers/todo/<date>-<name>-src/` with a TODO so the debt is recorded rather than
lost.

Anti-pattern to name explicitly: a patch script whose body is one long list of literal
find-and-replace pairs for a single manuscript. That is data wearing a script's clothes. The
harness goes to ResearchTools; the pairs belong in the audit plan the agent already emits,
in a form the harness can read.

### Adding or editing an agent, skill, or command

Follow the turnkey guide `docs/authoring-and-mirrors.md`: it names the canonical source
for each kind (`.claude/agents|skills|commands/`), the per-type doc-update checklist
(README, Architecture, the `.claude/CLAUDE.md` routing table, this file), and the mirror
regeneration. After editing any agent, command, or rule, re-run `.\install.ps1 -Profile
<active>` and commit the regenerated `.github/`, `.opencode/`, `.continue/`,
`CONVENTIONS.md`, and `AGENTS.md` mirrors together with the canonical change.

**`-Personal` is not optional when an agent was added.** The ordinary run never touches
`~/.copilot/agents`; only `.\install.ps1 -Personal` does, and it also copies the generated
prompt and instruction files into the VS Code user profile. Every agent or command added since
the last such run is invisible to those two targets. Measured 2026-08-30: six agents had no
Copilot CLI mirror and seven commands had never reached the VS Code user profile, with nothing
reporting either gap. `rt-observe` reports both as `lost`.

Skills have a mirror in exactly one harness - Codex, at `.agents/skills/<name>/SKILL.md`. In
every other harness a user-invoked skill is discoverable only via the routing table.

### Environments

Use the correct virtual environment for the layer you are working in, and run the relevant
tests manually before pushing (see `testing.md`). CI is `privacy-scan.yml` (free, static) plus
`review.yml` (billed, Claude-driven multi-dimension review on every same-repo PR, needs the API secret) - see `testing.md`'s
own `## CI` section for both.

## Evidence for R40 and R41 (Issue #137, 2026-12-19)

**R40, the licence header.** Measured 2026-12-17 with `git ls-files` and `git grep` on 1109 tracked files: 6 of the 464 `.py` and
`.md` files that mention a licence did so, and no `.ps1`, `.json`, `.yaml`, `.yml` or `.sh` file did. The licence of the repository is
PolyForm Noncommercial 1.0.0 (registered SPDX identifier, spdx.org, checked 2026-12-17), so a file copied alone showed no licence, holder or
author. The tool also keeps being improved by sessions that write into the clone with no git, by authoring that creates skills, commands and
agents, and by lab work that reaches GitHub through branches, forks and pull requests, so new files keep arriving. Four gates apply one tool:
the offline suite (a headerless file prevents `.rt-green.json`), the git pre-commit stage, the Claude Code `Write` guard and the
`license-header` workflow, which judges a pull request with the checker, data and `LICENSE` of the BASE branch. The tag
`SPDX-FileContributor` is defined by SPDX 2.2.2 (field FileContributor) and named by REUSE 3.3 as the tag to credit contributors (checked
2026-12-19). The holder is the maintainer personally, by the maintainer's statement of 2026-12-17 that professors own their teaching material
and articles; the university's policy was not checked. A header does not transfer a contributor's rights.

**R41, the licence notice.** A reminder, not a legal finding: the notification duty of the installer ("if the status of your use changes, a
notification is mandatory") is the licensor's condition of use, stated in the README and the installer, not a clause of the PolyForm text.
The notice stays in the chat because a deliverable, a transmitted message or an inference from a name would carry it where nobody agreed to it.

