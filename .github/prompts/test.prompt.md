---
description: "Run project tests"
---

<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-06-11
-->


Run the tests for the active project following the procedure in `.claude/rules/testing.md`.

Steps:

1. Read `.claude/rules/testing.md` to identify exact commands and working directories
2. Identify the correct Python environment: in ResearchTools the interpreter comes from `scripts/lib/rt-venv.ps1` (the "How to run" section of the rules file), in another project its own virtual environment
3. Display the full command before executing it
4. After execution, report: **tests passed / total** — list only failures with their short error message
5. For each failure, propose the most likely cause in one sentence

If the file(s) or topic given after the command in the chat message (if none was given, use the file currently open in the editor) is provided, restrict the run to that specific module or file.

the file(s) or topic given after the command in the chat message (if none was given, use the file currently open in the editor)

