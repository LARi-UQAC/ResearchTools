---
description: "Finish a branch"
---

<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-11-04
-->


Use the `finish-branch` skill with `the file(s) or topic given after the command in the chat message (if none was given, use the file currently open in the editor)` as the branch name (for example
`feat/my-change`). With no argument, ask which branch.

- If the branch's pull request is not merged yet, run Part 1 of the skill: regenerate the mirrors,
  then `scripts/test/run-all-checks.ps1`.
- If it is merged, run Part 2 of the skill: confirm the merge, check the main checkout, show the
  `finish-branch.ps1 -Branch <b> -Refresh` dry run, and add `-Yes` only when the owner asks.

The skill holds the procedure and the scripts hold the logic. This command adds none of its own.

