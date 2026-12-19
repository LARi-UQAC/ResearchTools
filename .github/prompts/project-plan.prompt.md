---
description: "Priced technical submission (project-plan)"
---

<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-19
-->


Turn a quote, product brief or set of Word requirement documents into a priced, risk-weighted
technical submission in LaTeX: tasks with hours, scope in/out, per-task risks with contingency,
risk matrices before and after mitigation, a weekly Gantt, quarter-hour billing, and pricing by
hour banks against a blended rate at minimum cost. Read the skill at
`.claude/skills/project-plan/SKILL.md` and follow its workflow.

Procedure:

1. Resolve from `the file(s) or topic given after the command in the chat message (if none was given, use the file currently open in the editor)` (or ask, grouped, if missing): the source documents (quote, brief,
   `.docx` requirement files), the project folder, and the house template if the client has one.
   A development plan, spec or tasks file is NOT this command's input (that is the planning
   workflow); this command produces a priced submission.
2. Convert sources (`pandoc -t markdown --extract-media=<dir>`), read every image, walk
   `references/quote_checklist.md`, and ask the user about each divergence before writing
   (AskUserQuestion).
3. Fill one JSON data file from `assets/example_project.json` (schema: `references/data_schema.md`),
   then `validate`, `compute --json`, `render` through `scripts/project_plan.py`, balancing the
   schedule on the session loads before writing the prose (steps 5 to 7 of the skill).
4. Invoke the `engineering-standards` skill for the standards and laws section (step 8) and
   finish with `latex-hygiene` (step 10). Compile and check the log (0 errors, undefined
   references and overfull boxes).
