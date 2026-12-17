---
applyTo: "**"
---

# Testing

Testing rules for any project in this workspace. Run the relevant suite from the correct environment
before pushing. The per-script inventory (one line per test, verifier and script) is NOT in this file:
it lives in `docs/reference/script-inventory.md`, which sessions do not load. Search it with Grep.

## Principle

- Test the behavior that matters: a script's contract (inputs, outputs, error paths), not its internals.
- Prefer fast, deterministic tests. Patch slow or network-bound dependencies (model loads, remote
  APIs) with fixtures so the suite runs offline.
- Compare floats with a tolerance (`assertAlmostEqual`, `places=2`).
- Document the expected timeout in a comment for any long-running test.
- A test that validates a published equation links to its canonical reference in a comment, and
  docstrings point to the documentation they depend on (formulas, validation rules).

**R20 - every suite asserts at least one failure path, not only the happy path.**
A test that can only pass proves nothing about the code. The defects that mattered here were all
caught by a negative case: a swept rung clamped above the native window, a tag that spills out of VRAM,
a truncated JSON header, a `create` on an existing file writing a numbered duplicate. A check with no
demonstrated failure is a check nobody has run.

**R21 - no test reads machine-local measured configuration.**
`.claude/local-model-config.json` is gitignored and describes one GPU, so a test that reads it passes
only on the machine that wrote it. Inject the number the test needs as a fixture, so the same suite
gives the same verdict on any clone.

**R34 - a fixture never carries a real identity.**
Test data, examples in a `SKILL.md` and plan snippets use fictitious names, emails and identifiers
(`Wick, J.`, `student@example.org`, `XXXX000000`), never a real student, co-author, account name or
machine path, even one public elsewhere. The privacy guard (`.claude/hooks/git/`) catches shapes, not
names, so this rule is the only protection for names. Measured 2026-10-01: the public repository
carried real student names in fixtures, and purging them took a history rewrite.

**R23 - a new test or verifier gets one line in the script inventory, and a changed CLI surface
updates that script's line.**
A new `Test/test_*.py` or `verify-*.ps1` is listed in `docs/reference/script-inventory.md` by one line
saying what it proves, with no hand-written count of tests (counts drifted). A new flag, renamed
subcommand or changed default updates the line of that script. Enforced, not asked:
`python scripts/docs/script_inventory_check.py --check` fails when a test or verifier is missing from
the inventory or a listed path no longer exists, and `scripts/test/run-offline-tests.ps1` runs its
suite. R15 (a documented claim about behaviour names the test that proves it, or is marked
unverified) is defined in `preferences.md`.

## How to run

- Interpreter: `scripts/lib/rt-venv.ps1` picks `.venv-skills` of this clone, then of the main clone
  (never a link into a worktree, R37), else it refuses and names the rebuild command (R8). `-Python`
  names one, `-AllowPathFallback` accepts the first `python` on PATH knowingly.
- One suite: `python <skill>/scripts/Test/test_x.py` (each file ends with `unittest.main()`). During
  a plan run only the suites of the files touched; the full suite once, after the last plan (owner,
  2026-10-17).
- `scripts/test/run-offline-tests.ps1` runs every `.claude/**/Test/test_*.py` it discovers, side by
  side (`-Jobs N`, default a share of the processors from `scripts/lib/rt-runner.json`). Three
  outcomes: PASSED, FAILED, NOT RUN (a suite that cannot import a third-party package). A full pass
  writes `.rt-green.json` with a hash per code file, any FAILED deletes it.
- `scripts/test/run-all-checks.ps1` runs that suite and then every `verify-*.ps1` in its own process
  (`-Only`, `-SkipSuite`, `-Exclude`, `-DryRun`, `-ReportPath`). It exits 0 only when every check
  passed. `verify-graph-health.ps1` is excluded: only `local-writer` may run it.
- Before a pull request: one `run-all-checks.ps1` after the last commit (order in `workflows.md`,
  R35). A fix made from another folder follows the protocol of the contract (green stamp, test, full
  suite, `-Sync`).

## Environments

Use the environment of the layer you work in, and never mix dependencies: `.venv-skills` (skills,
hooks, suites), `.venv-docs` (MkDocs), `.venv-pdf2md` (mineru), built by `setup.ps1 -InstallPython`.
Install with pip or uv and validate with `pip-audit` (see `security.md`).

## Environment variables

`SCOPUS_API_KEY` (required for Scopus work), and optional `UNPAYWALL_EMAIL`, `GEMINI_API_KEY`,
`GITHUB_TOKEN`, `S2_API_KEY`, `RT_PG_PASSWORD`, `RT_OO_USER`, `RT_OO_PASSWORD`. Scopes and the
fallback key file are in the inventory page. Scopus needs a campus network or VPN unless an
`--insttoken` is supplied.

## CI

Two workflows. `.github/workflows/privacy-scan.yml` scans the commits a push or pull request adds
with betterleaks (free, static). `.github/workflows/review.yml` runs a billed Claude review on every
same-repo pull request and needs the repository secret `ANTHROPIC_API_KEY`, which only the operator
adds. The design notes, residual risks and unverified points are in the inventory page, section
"CI (full notes)". The test suites themselves are run manually.
