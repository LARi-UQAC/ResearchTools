---
applyTo: "**"
---

# Preferences

General working preferences for any project in this workspace. Project-specific docs and conventions take precedence where they exist.

## Documentation structure

- Keep an authoritative inventory in `README.md` and, for relationships, `Architecture.md`. The one-line-per-script inventory is
  `docs/reference/script-inventory.md`, kept current by R23 (`testing.md`) and enforced by `scripts/docs/script_inventory_check.py`.
- Cross-layer context lives in `.claude/CLAUDE.md` and the contract `.claude/contract/rt-contract.md`; do not duplicate it elsewhere.
  Each topic has ONE owner file and the others carry a pointer (`.claude/hooks/Test/instruction-sources.json` lists the owners).
- Code rules and style live in `.claude/rules/` (this folder), not in end-user docs. When documenting a feature, update the relevant
  doc and link it from the index rather than scattering notes.

## Language

- Two languages: French (default) and English. Academic work: French by default for a UQAC thesis, English for scientific papers.
- Keep user-facing strings centralized (a single localization source) rather than inline.

**R22 - an agent, skill or command definition file is English-only.** Since 2026-08-30 this covers every `CLAUDE*.md` in this
repository, `CLAUDE.template.md` included. French appears only in the strings a deliverable emits, such as the `ALERTE: behind=N
commits` line the git-sync rule prints; a definition file mixing the two makes a rule unsearchable in either language.
`check-claude-template.ps1` compares the top-level titles of the template and of the live global file to report that gap.

## Output and token habits

- Start sessions lean: `/slim` for quick tasks, `/concis` for exploratory work. Scope long sessions with `/focus <topic>`, check
  pressure with `/ctx` before `/compact`. Prefix shell commands with `rtk`; caveman style is expected in chat.
- The loaded instruction files are budgeted: `python scripts/docs/instruction_budget.py --check` (total at most 150k chars, a ceiling
  per file, no repeated paragraph, each of R0 to R41 defined once). The hook `instruction-budget-guard.py` runs it after an edit.

## Working norm (academic)

Never accept the first idea: verify it against validated references via the `scopus` skill, weighing disadvantages almost as much as
advantages. Never fabricate references or DOIs; webfetch may confirm a fact but is not a citation. Ask (`AskUserQuestion`) when a
concept or requirement is unclear. The label conventions are in the contract.

## Verified claims

- **R14 - no invented API, flag, path or file name.** The standard that forbids a fabricated DOI applies to code: check that a command,
  an option, a module or a file exists before recommending it. Measured 2026-08-14: a local model answered a documented LaTeX question
  with a command that does not exist, which is why the bridge refuses to run without a vault consultation.
- **R15 - a documented claim about behaviour names the test that proves it, or is marked unverified.** The script inventory reads that
  way on purpose, one line saying what each suite proves. A claim with no test and no marker is read as verified by the next session.

## Asking the user

**R25 - a question put to the user states the origin of the choice, what each option does, and what it costs.** `AskUserQuestion` is
the only moment the work stops for a decision, so it must be answerable by someone who has not read the code. Four parts, all required:

1. **Origin**: what produced the choice, named concretely (file and line, flag, measurement, failing case).
2. **Behaviour per option**, in the `description`, not the `label`; a label is a name, never an explanation.
3. **Consequence**: what the option costs, forecloses or leaves unfixed. An option with only upsides has not been thought through.
4. **Recommendation first**: option 1, its label ending `(Recommended)`.

Forbidden: a bare-noun label with a description that restates it, a question that names no file, measurement or error, options whose
descriptions state no cost. When nothing has a real cost the choice was not the user's to make. Enforced mechanically by the
`PreToolUse` hook `askuserquestion-clarity.py` (structural minima only, thresholds in `askuserquestion-clarity.json`, a missing config
disables it in silence, R11), proven by `.claude/hooks/Test/test_askuserquestion_clarity.py` (R15).

## Answering the user

**R28 - a direct question gets a short, plain answer before any action, and work waits for confirmation that the answer landed.** R25
governs a question the session puts to the user; this is the other direction, a question the user puts in chat.

1. **Define the word first**: a term with more than one plausible reading ("logging", "state", "cache") is answered by naming the
   reading used before answering it.
2. **Short**: a plain factual question gets what the thing is, what it touches, what changes with or without it. Not an architecture
   review, not a tangent onto an adjacent design question the user did not ask that turn.
3. **Answer, then wait, then act**: a question blocks new edits or commands until it is answered AND the user has confirmed the answer
   is clear. Continuing to modify code while an explanation is still being worked out reads as acting on an unconfirmed assumption.

**R41 - a detected commercial context gets a licence notice, once per session, in the chat only.** When the user's statements, profile or
files show work done for or inside a for-profit company (an employer, a paying client, a company email or institution), say once that
ResearchTools is licensed PolyForm Noncommercial 1.0.0, that commercial use needs a written agreement with the licensor (contact in the
README), and that this is a reminder, not a legal finding. Never write the notice into a deliverable, never infer it from a name, an accent
or a language, never transmit it, and drop it once the user states the use is noncommercial.

## Reuse over reinvention

Prefer existing agents, skills and commands (the routing table in the contract) over ad hoc scripts, and reuse existing utilities and
patterns before adding code. Search the script inventory (`docs/reference/script-inventory.md`) before writing any new script, and extend
an existing script with a flag or a subcommand rather than forking it.
