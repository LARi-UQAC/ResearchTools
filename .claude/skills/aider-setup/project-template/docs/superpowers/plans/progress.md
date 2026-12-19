<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-09-25
-->

# Progress

**Ceiling {{CEILING_PROGRESS}} tokens.** It is a ledger, not a report: one
`## <filename>` section per plan and one line per step. The harness re-reads
it on every call, so prose here is paid for on every call of every plan.

One `## <filename>` section per plan. The heading must match the plan's
filename exactly: the harness reads that section to decide whether the plan is
finished.

Four marks, and only four:

- `- [ ]` not done
- `- [x]` done, with a short result after the text
- `- [~]` done in part, with one line saying what is written and what is left
- `- [!]` blocked, with one line saying what blocked it

The harness adds its own lines here: `- [x] tests pass` after the suite runs,
and `- [ ] audit: ...` for anything the audit says must be fixed before the
next plan starts.

## plan1.md
- [ ] add subtract to calc.py, with its test
