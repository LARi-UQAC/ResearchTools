---
name: project-plan
description: Use when a quote, product brief or Word requirement documents must become a priced technical submission in LaTeX: task hours, scope in and out, per-task risks with contingency by level, risk matrices, a weekly Gantt, quarter-hour billing, hour banks versus a blended rate at minimum cost. Also use to regenerate a Gantt or cost comparison after a change of hours, dates or rates. Not for a development plan or spec: those go to the planning workflow.
---
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-19
-->

# project-plan

Turn source documents into a priced, risk-weighted technical submission in LaTeX,
where every table, matrix, Gantt chart and number in the prose is generated from one
JSON data file. Change an hour, a date or a rate, regenerate, recompile: the text
cannot drift from the figures.

## Core principle

A quote is analysed before it is priced. Divergences and unvalidated proposals are
asked to the user (AskUserQuestion), then the corrected requirements are written,
then the work is decomposed and priced. Numbers in the prose are `\pp...` macros from
`generated/macros.tex`, never retyped, because hours, sessions and costs move several
times while the schedule is balanced.

## Workflow

1. **Read the sources.** For `.docx`: `pandoc -t markdown --extract-media=<dir> file.docx`
   and look at every image (bills of materials and mockups often contradict the text).
2. **Critical analysis.** Walk `references/quote_checklist.md`. Ask the user about
   every divergence and unclear idea before writing.
3. **Copy the templates** from `assets/` into the project `docs/` folder:
   `submission_template.tex` (full document), `gantt_template.tex`,
   `risks_template.tex` (stand-alone extracts), and `example_project.json` as the
   starting data file. When the user names a house template (cover page, legal note,
   logo), copy it too and remove its sections that do not apply.
4. **Write the progress table first.** The LaTeX file doubles as `progress.md`: list
   every production step with `\afaire`, switch a step to `\fait` only after it is
   validated, verified and complete.
5. **Fill the data file**: tasks with base hours and week windows, risks with
   likelihood and impact before and after mitigation, the mitigation hours and their
   host task, scope, rates, calendar. When the client can perform part of the work
   (hardware sourcing and certification, assembly, images, site installation, user
   manual), lower the provider hours and list each transfer in `client_tasks`. Put
   what is postponed in `improvements`. Schema: `references/data_schema.md`.
6. **Validate, compute, render**:

   ```bash
   python <skill>/scripts/project_plan.py validate data/project.json
   python <skill>/scripts/project_plan.py compute data/project.json --json
   python <skill>/scripts/project_plan.py render data/project.json --out generated
   ```

   Exit 0 done, 2 refusal (the message names the key), 1 failure. `render --dry-run`
   writes nothing.
7. **Balance the schedule** with `compute --json`: read `sessions` (hours, peak week,
   banks, blended hours) and move task windows until each session load sits near a
   multiple of the bank size and the peak week stays plausible for the people doing
   the work. Compare `pricing.hybrid.cost` with `pricing.unconstrained.cost`: the gap
   is the price of an unbalanced schedule.
8. **Standards and laws: invoke the `engineering-standards` skill** (Skill tool). Every
   submission has a standards and laws section, and no standard is written from memory.
   Use its entry point 1 on a new submission (find, fetch, justify each standard and
   law of the requirements) and its entry point 2 on an existing report (`check` the
   designations already written). It writes the evidence records (`docs/refs/`), the
   verdicts, `normes.bib` and `generated/normes.tex`. In the submission:
   - cite each standard with `\cite{}` right after its designation in the requirement
     sentence;
   - `\input{generated/normes.tex}` in the requirements section;
   - put `\bibliography{normes}` in a "References" section right after the conclusion,
     before the signatures;
   - run BibTeX between the two `pdflatex` passes, with `BIBINPUTS` on the folder that
     holds `normes.bib`;
   - finish with `std_refs.py check --verdicts` until only the skill's own
     `cited_not_required` rows remain.
9. **Write the prose** around the generated fragments with the macros, then compile
   (`pdflatex -output-directory=out`, `bibtex`, then `pdflatex` twice), check the log
   for `^!`, `undefined` and `Overfull`, and render the Gantt and matrix pages to PNG
   to look at them.
10. **Hygiene**: `latex-hygiene` (`chars`, `braces`, `refcov`, `aiscan --max-words 30`
    on a copy without `tikzpicture` and comments).

## Models (what the scripts compute)

| Quantity | Rule |
| --- | --- |
| Risk score | S = P x I, both 1..5. The level comes from the score bands, never from the cell position. |
| Billing increment | `cost.billing_increment_hours` (a quarter hour, 0.25): a started increment is billed from its first minute. Hours typed in the data file must be multiples of it (refused otherwise); every computed hour is a multiple of it; tables print two decimals (10.25), prose prints `hrs_txt` (261, 93.75). No table ever shows a tenth of an hour. |
| Task contingency | base hours x share of the HIGHEST residual level among the task's risks (max, not sum, so one uncertainty is not counted twice), rounded UP to the billing increment. No risk, no contingency. |
| Sums | every total (lot, project, session) is computed by the script from the rounded row values, so a table always adds up. Session hours are apportioned to increments by largest remainder and sum exactly to the project total. |
| Mitigation | planned hours added to the risk's host task. Net effect = total after - total before, reported with its sign. |
| Global score | slide-14 model: category A = max x (1 - mean score / 25), others = max x rating / 5, grade from `risk_model.grades`. |
| Weekly load | task hours spread evenly over the task window, lot contingency spread over the lot buffer. |
| Session price | for each session, k banks in 0..cap minimising P_b k + t_m max(0, H_s - h_b k). A bank pays off for a remainder above P_b / t_m hours. |
| Gantt | weekly pgfgantt, sessions and months as titles, one group per lot, one hatched buffer per lot (critical chain), a dedicated milestone row, finish-to-start links only between rows with no bar in between. |

## Traps already paid for

| Symptom | Cause | Fix in this skill |
| --- | --- | --- |
| `Package tikz Error: + or - expected` at `\ganttlink` | babel french makes `!` active inside the calc expressions of pgfgantt | load `\usetikzlibrary{babel, ...}` (all templates do) |
| Heat map with a red cell for "negligible impact, almost certain" | hand-placed colours mirrored horizontally | cell colour computed from the score |
| Link arrow crossing other bars or a milestone diamond | link drawn across intermediate rows | crossing links skipped and listed in `\ppLiensNonTraces`, milestones on their own row |
| End milestone label on top of the last bar or of a neighbour | label placed right at the calendar end | `gantt_right_pad_weeks`, and left label when a neighbour is within `gantt_label_gap_weeks` |
| `Overfull \hbox` of about 2 cm in the task table | long headers in `r` columns | fixed-width ragged columns |
| Prose claims mitigation saves hours while totals say the opposite | hand-written conclusion | `\ppEcartMitigation` + `\ppSensEcart` |
| Hours far too high when code is generated by a local model | coding hours estimated as human hours | `local_code: true`: hours = plan design, review, validation; state the measured generation rate |
| Quote judged too expensive | provider priced work the client can do, research-grade method for a simple problem | `client_tasks` with the hours removed, a simpler method, postponed items in `improvements`, and a dependency risk on the client deliverables |
| Cybersecurity requirement lost in the prose | wireless ban stated once in a paragraph | write it as a bold requirement, a standards-table row, a problem-table correction, a risk mitigation and an exclusion row |
| Hours shown as 10.4 h and totals that do not add up by hand | contingency rounded to a tenth, totals rounded separately | `bill_up` to the billing increment per row, totals summed from the rows (`hsum`), `apportion` for sessions |
| Prose says "billed by the actual hour, no minimum" | wording written before the billing rule was asked | state the increment with `\ppIncrementFacturation` and that a started increment is billed |
| Standard cited from memory, superseded edition (IEEE 802.3af/at) or wrong code (C22.1 in Quebec) | standards table typed by hand | step 8: `engineering-standards`, current edition from the catalogue, `\cite` beside the designation |
| Rounding up pushes a session past its bank (136 h for a 135 h bank) | contingency now billed by the quarter | re-run step 7 after any rounding change and move a window across the session boundary |

## Files

| Path | Role |
| --- | --- |
| `scripts/project_plan.py` | CLI: validate, compute, render |
| `scripts/pp_model.py` | load and validate the data file |
| `scripts/pp_compute.py` | scores, contingency, load, pricing, global score, billing increment (`bill_up`, `hsum`, `apportion`) |
| `scripts/pp_render.py` | LaTeX fragments and macros |
| `scripts/Test/test_project_plan.py` | offline tests, fictitious data |
| `assets/submission_template.tex` | full submission skeleton |
| `assets/gantt_template.tex` | stand-alone landscape Gantt |
| `assets/risks_template.tex` | stand-alone risk analysis (slides 14 to 17 model) |
| `assets/example_project.json` | fictitious starting data file |
| `references/data_schema.md` | every key, the generated fragments, the macros |
| `references/quote_checklist.md` | what to question in a quote, pricing traps |
| `engineering-standards` skill (ResearchTools) | standards and laws: evidence, verdicts, `normes.bib`, `generated/normes.tex`, `check` (step 8) |

## Known limitations

- Hours are spread evenly over a window: holidays are not removed from the calendar.
- A link skipped by the crossing rule is listed, not rerouted.
- The scripts cannot judge the hour estimates themselves: the provenance in
  `meta.hours_provenance` must say who estimated them and how.
- This skill was tested with offline unit tests and by compiling a real submission;
  it was not pressure-tested with subagent scenarios (the session that created it
  forbade subagents).
