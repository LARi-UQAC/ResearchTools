---
applyTo: "**"
---

# Code Style

General code and document conventions for any project in this workspace. Where a project ships its own stack, follow the matching
language section. The former long form of this file (measurement narratives) is in git (`git show 6c8c732:.claude/rules/code-style.md`)
and its evidence is summarised in `docs/reference/rule-rationale.md`.

## Rule identifiers

The numbered rules `R0` to `R41` are workspace-wide and stable; cite them by number in a review, a commit message or an audit plan.
Each is defined ONCE, in the file that enforces it (`scripts/docs/instruction_budget.py --check` fails on a rule defined twice or
nowhere): `R0` to `R13`, `R16`, `R17`, `R19`, `R27` and `R40` in this file; `R14`, `R15`, `R22`, `R25`, `R28` and `R41` in `preferences.md`;
`R18`, `R26`, `R29`, `R30`, `R31`, `R32`, `R33`, `R35`, `R36`, `R37`, `R38` and `R39` in `workflows.md`; `R20`, `R21`, `R23` and `R34` in `testing.md`; `R24` in `security.md`.
They are unrelated to the `R1.x` sentence rules of the `scientific-writing` skill. When adding a rule, update this line in the same edit.

## Naming conventions

The language of a piece of work is chosen in its `spec.md` (R26). Python: classes `PascalCase`, functions and module variables
`snake_case`, private `_snake_case`, constants `UPPER_SNAKE_CASE`, type hints always present in signatures (PEP 8, PEP 484).
JavaScript/TypeScript: classes and components `PascalCase`, functions and variables `camelCase`, constants `UPPER_SNAKE_CASE`, files
`kebab-case` or the framework convention. C#: classes, methods and properties `PascalCase`, private fields `_camelCase`, parameters and
locals `camelCase`. For any other language the spec states the convention and the rules below apply in its own syntax. LaTeX labels
(`fig:`, `tab:`, `eq:` with three words, `\cite{}` as first author, year, keyword) are in the contract
(`.claude/contract/rt-contract.md`); TikZ stays simple for the TiKZiT parser, with named styles in `.tikzstyles`.

### Size limits, and what they bind

The limit is on what a local model is GIVEN, never on how large a source file may be: a script invoked as a tool is executed, not read
into a prompt. Two things are given. The plan handed to `local-coder` shares one window with the code it dictates, so its budget is part
of the plan's design, specified when `superpowers:writing-plans` is invoked; without it, do not use `local-coder`, because Ollama
silently truncates a prompt over the window (to `num_ctx // 2 + 2` tokens) and reports success, losing the last instruction. The note
`local-writer` stages for the vault has a formal limit too, since a truncated note is written as though whole. Both are quarters of the
retained window, read from `.claude/local-model-config.json` (`models["<tag the resolver returns>"].retained_num_ctx`, written by
`optimize_ollama.py --sweep`, machine-local, R13), never a constant. `context_budget.py --task <prompt file>` measures the assembled
prompt against the live window and exits non-zero; `--scan <path>` is a review aid that splits nothing.

## Constants and configuration

**R0 - no hardcoded numerical value.** Thresholds, limits, timeouts, ports, window sizes, tolerances, target scores, retry counts, sample
counts and keys are read from a configuration file, or a database where the project has one, never written as a literal in the code that
uses them. A pure mathematical constant of the domain (the 2 of a mean, a unit conversion factor) and a value fixed inside a test fixture
stay in place. A value specified nowhere is an `AskUserQuestion`, not an invented default.

**R1 - no hardcoded path.** An absolute path, a vault root, an output directory, a binary location and any machine-specific home resolve
from an environment variable or a configuration file (`OBSIDIAN_VAULT` is the model). A path with no configured source is an
`AskUserQuestion`. A relative path resolved from the module's own location is not configuration.

**R2 - no hardcoded external identifier.** A model tag, an API host, a DOI prefix, an ISSN, a publisher name: exactly one module owns each
identifier class and every other caller asks it (`model_resolver.py` for tags, `doi_publisher.py` for DOI prefixes).

**R3 - a missing configuration value is an explicit error** naming the key and the file it was expected in. Never a silent default,
never a substitution with a weaker resource (see R8).

**R4 - a numeric key carries its unit and its provenance**: measured (script and date), specified (standard, journal or publisher rule), or
chosen by the user (name them). A number with no provenance cannot be revised.

**R5 - an enum-like literal comes from one table.** Roles (`writer`, `coder`, `session`), modes, statuses, KV cache types, note types:
define them once and import them.

**R13 - a measured number written into a rule, a document or a comment carries its date and what measured it.** The counterpart of R0:
a number in code comes from configuration, a number in prose comes with provenance. A bare number in prose is unrevisable.

## Data is not code

**R6 - a list of literals is data.** Find-and-replace pairs, keyword maps, per-venue tables, gazetteers, prompt catalogues live in a JSON,
CSV or YAML file the script reads, and the script holds the harness only (a patch script whose body is one long list of pairs for one
manuscript is data in a script's clothes).

**R7 - no per-manuscript, per-student or per-course specific inside repo code.** Anything true of exactly one document, candidate or term
is a parameter, a profile entry in `profiles/<name>.yaml` or a CLI argument; the project directory holds only a thin wrapper with no logic.

## Docstrings

**R27 - every function carries a header a caller can act on**, not a restatement of the signature. Mandatory: Purpose (one or two
sentences, what not how), Inputs (every parameter: name, type, meaning; `None` when none), Outputs (type and meaning of the return value
and any side effect). Optional: Details (an algorithm or edge case a reader would get wrong). Raises is mandatory as soon as the function
raises deliberately: the exception and the condition, never the message text. A private helper carries the same header, a one-line wrapper
Purpose alone. Comments inside a body explain WHY, never WHAT. Python: a module docstring states purpose and pipeline stage, and each
function uses the extended block (`Purpose:`, `Inputs:`, `Outputs:`, `Raises:` between two dashed lines); C# uses `/// <summary>` and
JS/TS JSDoc on public types and non-obvious members, with the same parts. Link a complex behaviour to its doc by relative path.

## Documentation standards

Diagrams: Mermaid preferred (`.mmd` sources, fenced blocks), SVG for complex layouts with the editable `.drawio` beside it, TikZ for
academic figures. Equations: `$...$` and `$$...$$` in Markdown, labelled and cited before they appear in LaTeX. Documentation files are
named `{category}-{topic}.md`.

## Error handling

**R8 - no silent fallback.** A missing dependency, key, measurement or model stops the run and names what is missing. Never substitute
something weaker and continue: the local bridge has no fallback tag, and a resolver naming no qualified model is an explicit stop.

**R9 - verify the effect, not the return code, whenever the tool is known to lie.** Read back the state that was supposed to change: the
Obsidian CLI exits 0 on a write that never happened (the outbox hook compares `st_size`), Ollama silently clamps `options.num_ctx`, the
daemon restart script exits 0 while an orphaned child keeps its VRAM (read `ollama ps` and `nvidia-smi`).

**R10 - every network and subprocess call has an explicit timeout and a bounded retry count** (the values follow R0), stated at the call
site or in the header. No unbounded wait, no unbounded retry loop.

**R11 - a hook, or any process running on someone else's behalf, exits 0 when its own dependency is absent, and says nothing.** Only a
real violation of what it guards exits non-zero. The wider the matcher, the more critical the rule: on 2026-08-27 a declared hook whose
script was missing refused Read, Grep and Bash for four turns.

**R12 - exit codes mean something, and the header says what.** 0 is success, 2 is refusal by design, any other non-zero is failure, so a
caller can branch on a refusal without parsing prose.

Python: validate required inputs at entry and fail fast with a clear message; catch network and timeout errors of HTTP clients explicitly
and surface an actionable message; never swallow an exception silently, log the cause. Web back ends: wrap external calls, handle
cancellation and timeout separately, return safe fallbacks and log with structured parameters.

## Script interface

**R16 - a state-changing script offers `--dry-run`, and a destructive path also requires `--yes`.** The dry run prints exactly what would
be done and touches nothing (`vault_consolidate.py --apply --yes` is the model).

**R17 - a state-changing script emits a machine-readable report beside its human text**, normally JSON (`bib_audit.py`, `deliberate.py`),
so a caller reads a field instead of matching prose and two runs can be diffed.

## Determinism

**R19 - no wall clock and no unseeded randomness in logic that must be reproducible.** A timestamp and a seed are injected by the caller
(`ollama_bridge.py` passes a seed); stamp the result after the work rather than inside it, so the same input gives the same output.

## Licence header

**R40 - every file of this repository carries the licence header, or is covered by the glob table.** Tracked files and files not yet
committed (`git ls-files --cached --others --exclude-standard`) start with the header written by `scripts/docs/license_header.py`: the
identifier read from `LICENSE`, the holder, the author and the creation date. A new file takes the author of the profile named in
`.claude/local-attestation.json` and never another licence. A file that cannot carry a comment is matched by the table of
`scripts/docs/license-header.json`, and a third-party file is listed there with its own licence. `license_header.py --check` is enforced by
the offline suite, the pre-commit stage, the Claude Code guard and CI. Evidence: `docs/reference/rule-rationale.md`.

## Logging

Python: `logging.getLogger(__name__)` per module, messages prefixed with a context tag (`[SCOPUS]`, `[VALIDATION]`). Other languages:
inject the framework logger and use structured parameters, not string concatenation.
