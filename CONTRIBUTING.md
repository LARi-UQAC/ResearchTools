<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-09-26
-->

# Contributing to ResearchTools

Thanks for looking at this before opening a pull request — it saves a review round-trip.

## Quick version

1. Fork the repository, work on a feature branch.
2. Follow the conventions in [docs/authoring-and-mirrors.md](docs/authoring-and-mirrors.md)
   when adding or editing an agent, skill, or command — it names the canonical source for
   each kind, the per-type doc-update checklist, and the mirror regeneration step.
3. Run `.\scripts\test\run-offline-tests.ps1` before opening the PR. It discovers every
   offline suite; a single failure, even in a skill you did not touch, means not finished.
4. Open a GitHub Issue for what the change fixes or adds, and add it to the
   [ResearchTools Roadmap](https://github.com/users/LARi-UQAC/projects/6) board — every PR
   needs a linked Issue with a Kanban card (R30 in `.claude/rules/workflows.md`), except a
   pure documentation fix with no behavioral change.
5. Open a pull request against `main`, referencing the Issue (`Closes #<N>`). See
   [.github/PULL_REQUEST_TEMPLATE.md](.github/PULL_REQUEST_TEMPLATE.md) for the checklist the
   review expects. It does not merge until the documentation for whatever it touched is
   updated in the same PR (R31) — the reviewer checks this before approving, same as tests.

Full detail (install scripts, junctions, mirror generation): [docs/manual/01-installation.md](docs/manual/01-installation.md#contributing-improvements).
Shared conventions (English-only definition files, agent/skill layout, local-model routing,
git/GitHub workflow): [docs/contributor-notes.md](docs/contributor-notes.md).

## Code of conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md).

## Where code belongs

Code written to fix or extend something in this toolkit lives inside the repository, at the
level of the skill, agent, or command that owns it — never as a one-off script in an unrelated
project directory. See `.claude/rules/workflows.md`, "Where code belongs", for the full rule
and its exemption test.

## CI and the privacy guard

Two automated checks. `privacy-scan` scans every push and pull request for secrets and
personal data (account paths, student codes and emails) — free, static, no model call.
Install the same check locally, once per machine, so a commit is refused before it is
published: `.\.claude\hooks\git\install-git-hooks.ps1` (needs
`winget install Betterleaks.Betterleaks`). `review` (Issue #65) runs a billed, Claude-driven
review (security-review and code-review; tech-debt and ai-firstify stay local) on every
same-repo pull request (not forks), once the operator has added the API secret (without it
the check ends neutral), and posts one priority-ranked finding list, updated in place on
each push; see the "CI (full notes)"
section of `docs/reference/script-inventory.md` for both workflows' full behavior. Test data uses fictitious identities only (rule
R34). Run the other tests manually before pushing — see
[docs/reference/script-inventory.md](docs/reference/script-inventory.md) for the full offline-test inventory.
