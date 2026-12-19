<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-19
-->

# project-plan data file (JSON)

One UTF-8 JSON file per project. Every number the scripts use comes from it, and a
missing key is a named refusal (exit 2), never a default. Text fields are plain text:
the renderer escapes `%`, `&`, `$`, `_`, `#`, braces. Start from
`assets/example_project.json`.

## Top-level blocks

| Block | Keys | Notes |
| --- | --- | --- |
| `meta` | `title`, `client`, `provider`, `date`, `hours_provenance`, optional `generation_rate_loc_per_hour` | Provenance of the hour estimates is mandatory (R4). The generation rate is a measured value when code is generated locally; absent, the macro prints "not measured". |
| `calendar` | `start_monday` (ISO date, must be a Monday), `weeks`, `month_names` (12 short), `month_full_names` (12 full), `sessions[]` (`name`, `start_week`, `end_week`, ordered, non-overlapping) | Week 1 starts on `start_monday`. Sessions drive the per-session bank pricing. |
| `risk_model` | `likelihood_labels` (5), `impact_labels` (5), `levels[]` (`key`, `label`, `min`, `max`, `contingency` share 0..1, `rgb`), `grades[]` (`label`, `min_pct`, one at 0) | Levels must cover scores 1..25 contiguously. Keys become colour names `ppRisk<key>`: letters only. |
| `cost` | `currency`, `billing_increment_hours` (smallest billed quantity, 0.25 for a quarter hour; a started increment is billed; every hour typed in the file must be a multiple of it), `bank` (`hours`, `price`, `max_per_session`, `provenance`), `blended` (`rate`, `people`, `hours_per_week_each`, `provenance`) | Method 1 = bank of hours, method 2 = blended hourly rate. |
| `assessment` | `categories[]` (`name`, `max`, and either `from_risks: true` or `before`/`after` ratings 1..5 with `why`) | Slide-14 global summary. Category A is computed from the mean risk score. |
| `lots` | `id`, `name`, `rgb`, optional `buffer_after` (task id) | Ids become colour names `ppLot<id>`: letters and digits only. |
| `tasks` | `id`, `lot`, `name`, `hours` (base), `start`, `end` (weeks, inclusive), `deliverable`, `risks[]`, optional `local_code` (bool) | `local_code: true` marks a task coded by a local model: its hours are plan design, review and validation only. |
| `risks` | `id`, `name`, `cause`, `before` {`L`,`I`}, `after` {`L`,`I`}, `host` (task carrying the mitigation hours), `mitigation_hours`, `mitigation` | L and I are integers 1..5. |
| `milestones` | `id`, `name`, `week`, `row` | `row` = `"jalons"` (dedicated bottom row, recommended), a task id, or `"buffer:<lot>"`. |
| `links` | `[[pred, succ], ...]` | Finish-to-start. Overlapping or bar-crossing links are not drawn and are listed in `\ppLiensNonTraces`. |
| `buffers` | `weekly_capacity_hours`, `provenance` | Buffer weeks of a lot = ceil(lot contingency / capacity). |
| `scope` | `[{domain, included[], excluded[]}]` | One table row per domain. |
| `client_tasks` (optional) | `[{id, name, replaces (task id), hours_removed, note}]` | Tasks the client performs under its own responsibility. `hours_removed` is what the provider no longer bills; it documents a reduction already applied to the `hours` of the replaced task, it is NOT subtracted again. Ids such as `C01` (not `J..`, used by milestones). |
| `improvements` (optional) | `[{name, reason}]` | Items moved out of the submission into continuous improvement, rendered as A1, A2... |
| `render` | `gantt_x_unit_cm`, `gantt_y_unit_chart_cm`, `gantt_y_unit_title_cm`, `gantt_right_pad_weeks`, `gantt_label_gap_weeks`, `matrix_cell_width_cm`, `matrix_cell_height_cm`, `provenance` | Display only. Pad weeks keep end labels off the bars, the label gap moves a crowded milestone label to the left. |

## Generated fragments (`render --out generated`)

| File | Content | Wrap in |
| --- | --- | --- |
| `colors.tex` | `\definecolor` for lots and levels | preamble |
| `macros.tex` | one `\newcommand{\pp...}` per computed value | preamble |
| `tasks.tex` | longtable of tasks (caption and label inside) | body |
| `risks.tex` | longtable risk register | body |
| `changes.tex` | longtable mitigation summary (slide 17) | body |
| `included_excluded.tex` | longtable included / excluded | body |
| `contingency.tex`, `summary.tex`, `costs.tex`, `sessions.tex`, `milestones.tex` | bare `tabular` | a `table` float with caption and label |
| `matrix_before.tex`, `matrix_after.tex` | `tikzpicture` heat maps | a `figure` float |
| `gantt.tex` | `ganttchart` | `\resizebox{\linewidth}{!}{...}` in a landscape figure |
| `gantt_legend.tex` | legend `tikzpicture` | after the resizebox, outside it |
| `client_responsibilities.tex` | bare `tabular`: client tasks and hours removed | a `table` float |
| `improvements.tex` | bare `tabular`: future improvements and reasons | a `table` float |

## Main macros

`\ppTotalApres`, `\ppTotalAvant`, `\ppIncrementFacturation`, `\ppEcartOptimum` (hybrid against the unconstrained optimum, wording follows the sign), `\ppHeuresBase`, `\ppHeuresMitigation`, `\ppContAvant`,
`\ppContApres`, `\ppEcartMitigation` with `\ppSensEcart` ("more" or "less"),
`\ppCoutHybride`, `\ppCoutMethodeUn`, `\ppCoutMethodeDeux`, `\ppCoutLibre`,
`\ppEconomieUn`, `\ppEconomieDeux`, `\ppBanquesHybride`, `\ppHeuresMixtesHybride`,
`\ppSeuilBanque`, `\ppMethodeUnPlafond` ("within" or "exceeds"), `\ppDebut`, `\ppFin`,
`\ppSemaines`, `\ppNbSessions`, `\ppPointeMax`, `\ppSessionPointe`, `\ppRisquesResiduels`,
`\ppGradeAvant`, `\ppGradeApres`, `\ppPctAvant`, `\ppPctApres`, `\ppNbTachesCode`,
`\ppHeuresCode`, `\ppDebitCode`, `\ppLiensNonTraces`, `\ppNbTachesClient`,
`\ppHeuresClient`, `\ppNbAmeliorations`. The full list is the head of
`macros.tex`.
