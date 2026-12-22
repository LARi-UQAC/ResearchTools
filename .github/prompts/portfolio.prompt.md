---
description: "WordPress portfolio migration (CIHR XML -> WordPress)"
---

<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-10-02
-->

Two modes share this command (skill: `wp-portfolio-sync`, agent:
`wp-portfolio-agent`): `/portfolio` runs the one-shot migration of a
researcher's final CIHR / Canadian Common CV XML export into their WordPress
portfolio, once; `/portfolio update <type> <description>` runs the recurring
update mode - one new entry, added to the researcher's dataset and pushed
AUTOMATED (owner decision 3: preview and dry-run are internal checks, the
chain ends with an after-the-fact report, and only an anomaly stops to ask).

Procedure:

Migration procedure (`/portfolio`, unchanged: it keeps its approval gates):

1. Resolve from `the file(s) or topic given after the command in the chat message (if none was given, use the file currently open in the editor)` (or ask, grouped, if missing): the path to the researcher's CV
   XML export, and the data folder (`--data-dir`) their researcher data lives in — a path
   outside this repository (the repository is public).
2. Delegate to the `wp-portfolio-agent` agent, which runs the full contractual pipeline:
   parse the XML, discover WordPress pages on a first run, preview every planned change and
   pause for approval, dry-run the push, push for real only after explicit approval, and
   verify the public pages.
3. Report the agent's own ✓/✗ exit checklist, the per-page push results, and the public-page
   verification outcome.

The website becomes the source of truth for whatever this migration pushes. Never ask the
agent to re-run the migration over a page the researcher says they have since edited by
hand — the agent's Step 4 is built to catch exactly that and will stop on its own.

Update procedure (`/portfolio update <type> <description>`): delegate to the
same agent's "Update mode" section. Prerequisite: the dataset must be SEEDED
(the plan-3 `seed_dataset.py` procedure ran once against the mapping's
`source: dataset` entries) - without it the agent stops and reports that the
seeding must run first; it never bootstraps a dataset of its own. The mode
runs the automated chain and reports after the fact; the migration's two
approval pauses never gate an update, and `--accept-drift` is used only on
the owner's explicit instruction in the conversation.

Respond in French unless the active file is in English.

the file(s) or topic given after the command in the chat message (if none was given, use the file currently open in the editor)

