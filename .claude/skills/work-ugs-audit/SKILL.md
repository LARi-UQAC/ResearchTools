---
name: work-ugs-audit
description: "Grade undergraduate student reports in PDF against the professor's rubric, with local models only, then annotate each PDF and append a correction annex: grading, correction, rubric, language, figures and references, with a batch calibration across reports. The reports are confidential, so no cloud model reads them. Trigger on: grade the reports, correct the student reports, grille de correction, corriger les rapports, rapport de laboratoire, premier cycle, /work-ugs-audit."
allowed-tools: [Read, Bash]
---
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-11-14
-->

# work-ugs-audit

Grading of a folder of undergraduate reports (PDF), one report at a time, by the local models of this machine.
Python is `.venv-skills`. Every threshold, role name and count is in `assets/ugs_config.json`, each value with its
provenance, and a missing key is a named error. The `work-ugs-audit` agent drives this skill and stays blind to
the reports; a professor can also run the driver by hand.

## What it does

For every report: cut the PDF into pages and figures, grade each rubric item with evidence quoted from the
report, review the language with the `language-review` table, review each figure with the `figure-review`
skill (scope `undergraduate`), check the cited references, audit the grades with a second model, review the technical
content (the `review` step below), then write an annotated PDF and a correction annex. Across the batch it measures the spread of the totals and, when they fall
out of band, offers a calibrated second loop.

## Preparation, in order

`prepare` runs these steps for each report before any model is called. (1) The language is detected once from the
text layer and stored in `report_meta.json`. (2) The OCR preflight (`text_quality.ocr_preflight`) runs a real OCR
probe for each language and refuses before any write when Tesseract does not answer (`TESSDATA_PREFIX`, the `fra`
and `eng` data). (3) Pages holding replacement characters are repaired by OCR in the detected language; a page with
sound text keeps its text, and an OCR that returns nothing keeps the original text and flags the page. (4) Excluded
pages (cover, signature table, version table, `page_roles.py`) are replaced by a one-line marker; their text goes to an
`excluded` folder and they are never graded. (5) `front_pages.py` finds the front-matter roles from the page texts
(cover, version and signature page, executive summary, table of contents, list of figures, list of tables) and the
first body page, written as `front_roles` in `report_meta.json`. Every front page but the summary is skipped by the
element extraction, and each role has a language mode (`none` for the cover and the version page, `spelling_only` for
the contents and the lists, `full` otherwise). (6) `front_matter.py` reads the declared counts and printed numbers of
figures and tables from the lists, or from the contents pages that hold them (`declared_figures`, `declared_tables`;
a list that cannot be found is `None`, never 0). (7) Elements are extracted with a type (`figure`, `table`,
`table_image`, `logo`) through the count loop of `count_loop.py`: an attempt is accepted when the titled numbers
match the declared ones, otherwise the extraction runs again with the next settings, up to
`extraction.count_max_iterations`, every attempt kept in `figure_attempts`, and a rejected attempt leaves no file.
(8) A table drawn as an image (a table title over a picture, or an untitled region whose OCR gives a grid) is read by
OCR at `text.ocr_dpi` in the report language and rebuilt as a Markdown table by `table_image.py`; when no usable row
comes back it is `table_image_unreadable` with a `status_reason` of counts only. (9) Each table and each rebuilt
table image is added to its page text under the heading of `assets/table_text.json`, in the report language.
(10) `count_check.py` compares declared and titled numbers per type and writes `figure_count_status` and
`table_count_status` (`ok`, `mismatch`, `not_found`) with the missing and extra numbers. An element without a title
never counts and never stands in for a number: it is listed in `untitled_figures` or `untitled_tables`, its file goes
to `figures/untitled/`, and it is still judged (a missing title is a fault).

Files of a report: `figures/F<X>.png` for each titled figure and `figures/T<Y>.png` for each table drawn as an image,
X and Y being the numbers printed in the titles ("Figure 2.3" gives `F2.3.png`). Ruled tables and logos write no file.
The figures folder therefore holds exactly one file per declared figure and per image table.

Vocabulary, the same in the code and the annex. A **title** names the whole figure or the whole table and starts with
a marker word (Figure, Fig., Tableau, Table): a figure title is usually below the figure, a table title above it. A
**legend** is the text inside a figure that explains its series or symbols; a table has no legend. **Notes** are the
lines under a table (Note, Source, an asterisk). The element type is `figure`, `table`, `table_image` (a table drawn as
an image, rebuilt by OCR) or `logo`; only a `figure` is judged as a figure.

Titles in the image and placement (Issue #126 plans 24 and 25). A title drawn inside a raster figure is read in the
top or bottom band of `extraction.in_image_title_band_ratio` of its height (`element_labels.find_in_image_title`), with
its position `in_image_top` or `in_image_bottom`; the element then takes its printed number as its id and file name,
as a text title does. A title is placed by the house rule: a figure title centred below the figure (or centred on the
text column), a table title left-aligned above the table; a title drawn in the image is always a finding. The annex
row `title_placement` lists the ids of the findings, and its annotations carry the comments of `title_placement_comments`.
Alignment is measured on the title's own lines against the element edges (plan 28, owner 2026-11-27): the last line centred
means `center`, the first line at the left edge means `left`; the tolerance is `centre_tolerance_ratio` of the element
width. Each finding is a note on the stored title rectangle (`title.rect`), so a quote no page holds still gets its note.
Appendix pages after the references are body pages; `assets/section_terms.json` adds the words of a section (a
timesheet analysis, for instance) to the page search.

Language step. A word written correctly is never a spelling finding: a finding is refused when its proposal equals its
quote, or only swaps spellings listed in `assets/accepted_spellings.json` (both spellings of the 1990 French reform);
the count is `rejected_correct`. Findings dropped by a `spelling_only` page are counted in `dropped_scope`.

A comment written in another language than the report's is replaced by its label in the report language, counted as
`comment_language_replaced` (`ugs_language.py`, Issue #126 plan 22).

Language classes and penalty (owner, 2026-12-07, plan 42). Every language finding is classed by one of six codes of the
shared table of `language-review` (scope `undergraduate`): O orthographe d'usage, G orthographe grammaticale, V
vocabulaire (the word), S syntaxe et construction, P ponctuation (the sentence), C cohesion (the text). The model is shown
them by level with a definition, the schema of its answer makes `code` an enum of the six, and a finding with another code
is rejected. The old codes (SP, AG, PN, SST and the others) stay in the table for the research auditors and are never
offered for a student report. A `spelling_only` page keeps the classes marked `spelling` (O and G). A sentence cut by a
page break is completed at the bottom of its page with the start of the next page and the fragment at the top of the next
page is dropped, so it is judged once and whole (`page_cut.py`, `assets/page_cut.json`, `language.cut_*` keys).
The PDF note starts with the class, `<label> (<code>) : <text>` (`ugs_assemble.language_annotations`, formats in
`annex_labels.json`). `language_count.py` counts the errors by class, the pages judged (the pages with a record), the
average per page and chooses the band on the exact average (`assets/language_penalty.json`: under 1.5 none, from 1.5 2
percent, from 2 5 percent, from 2.5 10 percent, an edge belongs to the higher band). The penalty is that percent of the
maximum of the grid, read from the rubric of the report (10 percent of 24.5 is 2.45 points). `totals.json` keeps `total`
and adds `language_penalty_percent`, `language_penalty_points` and `total_after_penalty` (never below 0); no item score
changes, the batch statistics keep the total before the penalty, and `grades.csv` carries both. A page that did not run
makes the count incomplete: no penalty, and the annex table says so. A `language.json` written with the old codes is
refused with the remedy to run the language step again. The same count is written to `language_count.json` and printed
as the last table of the annex.

Grades. Each item of `grade.json` keeps every field the model gave, above all the score. The `validation` field holds
`ok` or the code of the refusal (`quote_not_found`, `evidence_missing`, `score_above_max`, `unknown_status`, and the
others of `GRADE_CODES` in `ugs_grade.py`). A refused proof keeps its score and counts in the totals, with its label in
the annex. A score that cannot be used (absent, not finite, above the maximum) gives status `not_run`, a null score,
and the raw value in `model_score`. A score above the maximum is asked again once, and `not_applicable` is accepted only
for an optional item (Issue #126 plan 22). A score that is not finite gives `model_score` null and its text in
`model_score_raw`, so `grade.json` is always strict JSON. Each record also carries `missing`: the element that is
absent or wrong in the report and cost the points, in the report language, empty at the maximum score, cut at
`grade.missing_max_chars` characters. It is model text saved in
`grade.json` only; it never reaches the ledger, a log or the dashboard. The ledger line carries the code as its note,
and `attempts` counts the tries. The auditor receives `missing` and `comment`, never the validation fields. When the auditor
disagrees, ONE call to the grader (the grade role, never the auditor's own call) carries the disagreement (owner, 2026-12-18,
`prompts/arbitrate_item.md`): the grader's verdicts and the auditor's for each element, the note and level the code computes from
the auditor's verdicts, and the auditor's justification. The prompt says the auditor is not perfect and must be challenged, and also
that the disagreement must be checked seriously: the grader searches the pages for each element in dispute and every present or
partial verdict keeps its page and its quote verified by the code. The grader decides the final grade and there is no second audit.
The item is `agree` when the final verdicts equal the auditor's; otherwise it is flagged and keeps the auditor's reason in
`grade.json` only, `audit_reason`, with `arbitration` saying `changed` or `maintained`, so a flag explains itself. A grader call
that cannot run leaves the record as it was with the audit `not_run`. Like the comment, the reason is model text: they never reach the ledger, a log or the dashboard. A disagreement saved without its reason is audited again once, and its new verdict replaces the old flag and reasons. A rated item whose audit did not run (a window too small for its prompt, a model that failed) is unaudited: the audit line is blocked with `not_run=N`, and `run --retry-blocked` opens that line so the next run audits those items again. An item that was never rated has nothing to audit and is not counted.

The auditor gives its own note (owner, 2026-12-07, plan 35). A disagreement no longer blocks the audit line: the line is done with the note `disagree=N`, the item stays flagged in `grade.json`, and nothing is normalised. Besides its verdict and its reason, the auditor answers with its own verdict for each element of the grade, in the order of the grade (`present`, `partial` or `absent`). The code, never the model, turns those verdicts into `audit_elements`, `audit_score` and `audit_level` with the same scale, partial weight and rounding as the corrector's note, and an answer with the wrong number of verdicts is asked again. The corrector's `score` stays the note of the totals, the batch statistics and the annotations: the auditor's note is an addition, and the professor decides the final note. A grade saved before this change has no auditor note and is audited again once. Each loop also writes `loop-N/models.json` once, with the role and the model of the corrector and of the auditor (a run with an injected call records the role names and no model).

Sections (owner, 2026-12-07, plans 37 to 39). An item is graded and audited on the exact pages of its own section of the
report, never on pages picked by keywords. The grade step first runs `ugs_sections.locate_sections` once per loop and saves
`loop-N/Rxx/sections.json`. The map is the headings of the page files (`#` lines in document order, minus the extracted-table
and the figure or table caption lines listed in `assets/section_headings.json`). Each heading has a depth: the parts of its
number (3.1.2 is 3), a single number that does not go beyond the last chapter is a list item inside it, an unnumbered contents,
list, references or appendix heading is depth 1, any other unnumbered heading is one level below the last numbered one. The
section of a heading runs to the next heading of the same or a shallower depth. A heading whose title equals the item title
(number, accents and case ignored) and is the only one of its depth is assigned by the code with no model call. For the other
items one model call per item shows the headings (id, the pages of their section, the title indented by depth, the first
`sections.heading_text_chars` characters of the text under it) and the item (its title, the first `sections.item_text_chars`
characters of its text, the sub-titles of its text) and returns the ids of the headings that open its section; an annex that
belongs to the item is a second heading. The code refuses an unknown id and a heading another item already holds (the later item
is asked again naming the holder; a title match keeps its heading). An item still without a section (no heading, a conflict, no
valid answer) gets a second question over the headings no item holds: the closest one by meaning, not by identical words
(`prompts/sections_similar.md`, the model answers `match` `close` or `weak`). A `close` answer assigns the section (`how` is
`similar`); a `weak` one assigns nothing and is kept as a `suggestion` for the professor. `how` in each entry says `title`,
`model`, `similar` or `user`. What stays without a section is `section_not_found`, `section_conflict` or `section_invalid`; a
section whose pages do not fit the window is `section_too_large`: all are `not_run` grade records that name the code, and the
grader is never shown fewer pages. The auditor and the arbitration see
the same pages, and a quote is verified on them only. The note of a rated item is highlighted on the title of its section, one
note per title, never on a quote; the PDF page fallback of the note stays for a title the PDF does not hold. A report with no
heading gives `section_not_found` for every item. `run --retry-blocked` keeps `sections.json`, which holds the professor's
assignments, and reopens the item, which is then graded on the section the professor gave it; a rated item keeps its grade and the audit then uses the new map. A loop graded before
this change has no `sections.json`: its audit locates then, and its annotations stay on the quotes. Measured 2026-12-07 on three
real reports with the local grader: 9 to 12 of the 12 items got a section, the others were named blocks (`section_conflict`,
`section_not_found`) for the professor.

Page counter (owner, 2026-12-07, plan 43). A grade record names the pages shown to the model, `pages_sent`, and an
audited record the pages the auditor was shown, `audit_pages_sent`; neither reaches the audit prompt. `page_coverage.py
--work W --report R01 [--loop N] [--json]` reads `report_meta.json`, `sections.json`, `grade.json` and `language.json` and
gives the same numbers on every run, with no model and no clock. Pages are sorted into excluded (the cover and the
signature pages), front (the roles of `assets/page_coverage.json`: the contents and the lists), blank and content. A
content page is covered when an item whose section is ok holds it and the record lists it in `pages_sent`; a record
written before `pages_sent` existed has none, so its section pages are read and the item is listed under
`records_without_pages_sent`. A page of a rated item's section that was not sent is a refusal (exit 2) naming the item and
the pages. The language step is read against the pages it should have judged. Exit 0 every content page is covered and the
language step missed none, 1 pages are listed, 2 refusal. When the sections are located, each heading that opens content no
item holds gets one more question (`prompts/sections_uncovered.md`: which item does it belong to, `close` or `weak`): a
`close` answer adds the heading to that item as one more range, a `weak` one is a suggestion in the map, and what stays
uncovered makes the report `needs_review` like an item with no section. `sections --assign R01:I05=S12,S75` takes a list of
headings, the first one gives the title the note sits on and the others are further ranges, and `sections --confirm` accepts
the uncovered pages as they are. The run line of each report carries `content_pages`, `covered_pages`, `uncovered_pages` and
`uncovered_ranges`, and the annex table of checks has a row `page_coverage` with the same numbers. Measured 2026-12-11 on
the real R01: 95 pages, 1 excluded, 5 front, 89 content, pages 90 to 95 (the annexes after the references) held by no item.

Owner choices by pages and a file (owner, 2026-12-17). A choice is `R03:I05=7-12` (pages), `R03:I05=S12` (a heading of the map), `R03:I05=S12,p20-22` (both) or `R03:I05=none`; pages are checked against the report. The choices live in `loop-N/sections_owner.txt`, one line each, with a line `confirm` (every report) or `confirm R03`. The program creates it once, with a commented example, and never rewrites it, except to record a choice given with `sections --assign` or `--confirm` (a line for the same item is replaced). `run` and `auto` read it before settling the sections, so editing it and running the same command again is enough. `sections_map.md` is rewritten at every run and says so (measured 2026-12-17: hand edits of the map were lost). An item given pages only has no title: its note sits on its first page. `scripts/report-ugs-correction.bat` passes the driver subcommands `sections`, `annex`, `equations`, `status`, `preflight`, `batch`, `run` and `prepare` straight to `ugs_driver.py`, so no other program is needed, and its help says so. The `sections-review` refusal names the owner file and the exact launcher command.

One model on the card (owner, 2026-12-17). The voice panel of the dashboard needs the card for its language model and its speech model, and a second model loaded beside a run's model ended in a CUDA out-of-memory error (measured 2026-12-17, daemon with NUM_PARALLEL=2 and MAX_LOADED_MODELS=4). `ugs_bridge.Residency` makes room before every request and every token count: the first request of a run unloads everything the daemon holds, a model that is not the one asked for is unloaded, the same model at another window too, and the unload is read back from the daemon within `driver.evict_wait_s` (else the run stops, R8, R9). The card is freed again when the process ends. Settings: `driver.evict_request_timeout_s`, `driver.evict_wait_s`, `driver.evict_poll_s`. Section boundaries, pages read by their content and headings checked against the PDF (owner, 2026-12-17). Boundary: a section that starts or ends in the middle of a page is cut at the heading line. The heading list of the map gives the line (`S04  p3 l5  3 Solution`), and the grader, the auditor and the technical review get the page text without the part of the page outside the section (`[...]` marks the cut, `ugs_sections.entry_segments` and `pages_for_item`). Content pass: once per report, the content pages no item holds are read, in runs cut at the pages where a heading starts (`prompts/sections_pages.md`, text bounded by `sections.uncovered_text_chars`), so words under no clear heading are recognised too. A `close` answer gives the pages to the item (`how` is `content`, or `added_pages` on an item that has a section), `none` settles them as belonging to no item, a `weak` answer is only shown. An item the owner chose is never changed, only a `page_suggestions` guess. Heading check (`heading_check.py`, settings `headings.*`): before the sections are located, each heading is compared with the text layer of the PDF. Printed larger or bolder than the body text it is confirmed with no model. A heading printed in the body style, or absent from the text layer, and a line that looks like a heading and is not listed (bounded, with running headers, captions and the page edges left out) go to the vision model, one call per page, on the image of the page (`prompts/heading_check.md`, role `ugs-vision`). A rejected heading is dropped, a confirmed line is added at its line of the page text, the ids and depths are given again, and the report is saved in `sections.json` as `heading_check` and shown in the map (`Titles checked against the PDF`). A PDF with no text layer, or no PDF, keeps the headings and the map says so. `sections --relocate [--only R03]` keeps the saved file as `sections.before-relocate.json` and locates again with these checks, the owner file applied again. Known limits: the check reads a title the model confirms on its own line of the page text, so a title that the page text spells differently is `unplaced` and only reported; and `--relocate` acts on the current loop (a later loop that has no file of its own still starts from the earlier loop's).

Confirmation before grading (owner, 2026-12-07, plan 41). `ugs_driver.py sections --work W [--only R] [--assign R01:I05=S12 ...]
[--confirm] [--relocate] [--plain]` settles the sections of every report before any grading. It locates the reports that have no `sections.json`
in the current loop, writes `loop-N/sections_map.md` (for each report the item to section table with the pages and how each was
found, the reason and the guess of an item with none, and the heading list to pick an id from), applies the assignments (an item
to a heading id of the list, or to `none`; a heading another item holds is refused) and, with `--confirm`, records that the
professor accepts the items that have no section. Its JSON lines hold ids only (`status` ok, confirmed or needs_review, the
unresolved item ids and the map path), because the headings of a report are report text: the agent never opens the map, the
professor does, or reads it in the terminal with `--plain` (always in `auto`). `run` and `auto` locate any report that has no
file and refuse to grade (exit 2, `sections-review`, `run_done.json` `stopped_at` step `sections`) while a report has an item
without a section that is neither assigned nor confirmed; `--steps` that name none of grade, audit and assemble skip that check. A new loop takes the `sections.json` of the nearest earlier loop (the same pages, the same assignments and confirmation), so the model is not
asked again and nothing is lost. An item left without a section after the confirmation stays a named block (`section_not_found`,
`section_conflict`, `section_invalid`, or `section_pages_missing` when no page of its section is in the report).

Elements and levels (Issue #126 plan 25, review round 1). The model lists the elements a rubric item asks for and gives each
a verdict: `present`, `partial` or `absent`; a present or partial element carries its page and a quote, checked on the page
by `quote_match.py` (review round 2). A quote matches in three tiers: a key tier (NFKC, case, invisible characters,
Markdown, table bars and every non-alphanumeric character removed on both sides), an elision tier (fragments around `...`
found in order) and a fuzzy tier (accent-folded words in order, share `grade.quote_min_word_share`). Every tier needs
`grade.quote_min_chars` and `grade.quote_min_words`; the page searched is the named page within `grade.quote_page_window`;
a quote over `grade.quote_max_words` skips the fuzzy tier; at most `grade.max_elements` elements are verified. An unverified
present element counts as `grade.unverified_present_counts_as`, an unverified partial one counts as absent, so a quote that
cannot be found costs that element and never refuses the item. A quote that is absent or shorter than `grade.quote_min_words`
words on a present or partial element is different (plan 31): the model is asked again (up to `grade_retries` times), naming the floor, and a final
failure refuses the item with `evidence_missing`, even when another element verifies, so an item once graded `ok` with such a
quote can now be `not_run`. The record of each element keeps the word and character count of its quote, never the quote, so a
block or a lost element can be explained from the record alone (plan 31, R01 acceptance). The code computes the level from the verdicts (`assets/grade_levels.json`):
all present gives `complete_correct`, none present or partial gives `absent`, otherwise the share of present elements (a
partial one counts `partial_weight`) selects a band. `exemplary` comes only from an explicit `exceptional` claim, and only when
every element is present and every quote is verified; a refused proof never keeps it. The points come from the elements, not
from the level (owner, 2026-11-27): the maximum times the sum of the element credits (present 1, partial `partial_weight`,
absent 0) over the number of elements, rounded to `grade.score_step` (0.001 point). The elements are the rubric's own
(`rubric.element_regexes`: the checklist lines, else the numbered points), each answered by its id (`elements_mismatch`
when the ids differ, asked again once). Each lost element is named in the item comment with its lost points, and a
comment that opens on the whole report (`grade.comment_forbidden_openings`) is asked again once, then its sentence is
dropped (`comment_code`). The level stays in `grade.json` for traceability and decides no points. An item with no rubric
element must name at least `grade.min_model_elements` (3): fewer is asked again once, then the item is rated with the code
`elements_few`, and the annex marks it for the professor's check. The item keeps its points and its record is not flagged
(`flag` false), so the ledger step is not blocked by it. The 3-element minimum is a speed bump, not a guard: the real
protection is a checklist in the rubric, which fixes the elements; a model naming three trivial verified elements still
earns the section. A rated item with no verified quote is refused
(`evidence_missing`, asked again once, the answer with the most verified elements kept), except an item whose every element is
absent with a `missing` text, which is level `absent`, score 0. An empty element list is `elements_missing` and fewer elements
than the rubric checklist is `elements_too_few` (asked again once). `model_score` holds the element
summary ("present N, partial N, absent N"). A not_applicable answer carries no score and no evidence (`not_applicable_with_score`).

A report whose language cannot be decided (no text layer and no metadata) is refused in preparation with a named
reason, and the other reports continue. A page with no text layer is sent to OCR and, when still empty, listed in
`unreadable_pages` of `report_meta.json`.

The annex is written in the document language (labels in `assets/annex_labels.json`) and its table fits the page. The table shows two notes per item and per loop (owner, 2026-12-07, plan 36): the corrector's note and the auditor's note, each column headed by its role and the model that gave it (read from `loop-N/models.json`; a loop that ran before the file existed shows the role only). The annex of loop 2 adds two more columns, headed Revision 1, read from the earlier loop's own `grade.json`, and so on for each loop, so the professor sees every note and decides the final one. A missing note is a dash, never zero, a total row follows with a total per column (the auditor's total only when every rated item has a note), and a missing earlier loop is a named error. The widths always add up to 100 and the comment keeps `layout.comment_min_percent`. The student-facing comment of the item is unchanged. Its
last section holds five checks computed by `crossref_checks.py` on the report's own text and elements: every figure
cited, every table cited, figure numbers increasing, table numbers increasing, equation numbers increasing. Each check
gives `ok`, `not_ok` or `not_applicable` with the numbers concerned only. A gap in the numbers lists at most
`checks.max_gap_numbers` numbers, and a number above `checks.max_number` is refused. Five more rows follow:
`citation_placement` (see below), `figure_counts` and `table_counts` (declared against titled numbers, from
`report_meta.json`), `untitled_elements` (figures and tables without a title), `title_kind` (an element whose printed title says Figure but is a table, or the reverse: the ids, from the script's ruled-table signal or the vision kind; each one gets a PDF annotation on its caption), `appendices` (every appendix listed in the contents is found after the references, and every
appendix found there is listed; markers in `front_matter.json`). `citation_placement` finds a numeric citation after
the sentence's period, ". [5]", on body pages; an abbreviation of `assets/citation_rules.json` such as "et al." before
the bracket is not a finding; each finding is also annotated in the PDF.

Citation tables (owner, 2026-12-08 and 2026-12-09). After the checks table the annex holds three validation tables,
one for the references, one for the figures and one for the tables, written by `citation_table.py` into
`citations.json` (numbers and flags only, never text of the report). Each listed reference and each titled figure or
table must be cited in the body, and at least one citation must stand in a sentence, whichever it is
(`sentence_split.py`, a sentence holds at least `checks.min_sentence_words` words, 4). A figure or table is also
cited when a caption, a table cell or the text of its own page names it, and a citation such as "the table below" counts
as text without a number. The column "text adequate" has three values: Oui, "-" (unclear: the script cannot decide) and
Non. The script alone says Oui or "-". Non comes only from the local model's verdict of the figures step
(`cited_with_content`, read only from a record that carries `citing_source`), since a text that does not present the
figure or table needs a reading. `reference_table.py` lists every reference of the list with a cited flag
(`references.json`) and judges by script the two rubric elements `citation_in_text` (the list against the numbers cited,
a sentence required) and `reference_presentation` (the placement rule and the bracket numbering); their fragments are
in `assets/script_elements.json`, so those two elements take no model call.

Local actions. While it runs, each local role emits action records built by `ugs_events.py` from identifiers only:
the report id, the item id, a page range, the base name of an output file, a mark. No prompt, reply, quote or report
text is recorded. `rt-observe` shows them as the steps of the role's lane.

## Figure check (first phase of the step `figures`, plan 45)

Owner, 2026-12-17: the script that finds the pictures can miss one (measured the same day: a page-background rectangle hid the
pictures of three reports of a batch), an evaluation item may rest on that picture alone, so the local vision model must validate
the work of PyMuPDF on every page, at the cost of slowness. Before the figures are judged, `figure_check.py` shows the vision
role the image of EVERY page that is not excluded, text pages included, with the list of what the script found there (type, place
as fractions of the page, title), and asks which listed elements it sees and which pictures are missing from the list. A picture
it names becomes an element `found_by: vision` (id `F-uv01`, cropped from the page into `figures/untitled/`, no title, a caption
only when a line of the page holds it exactly), then put through the rules of the preparation (`report_prepare.classify_added_elements`: an untitled picture whose OCR rebuilds a grid becomes a table drawn as an image `T-iv01`, and the title kind is decided as for any element), written once to `elements.json` with its `vision_id`, and the figures step judges it like any other. The text of a table read this way reaches the element and the review, not the pages already graded.
A logo and a speck (under `figure_check.min_box_share` of the page) are ignored and counted, a box covered by an element of the
script (`figure_check.overlap_max_share`) is a duplicate and the script's rectangle wins, and nothing the script found is ever
removed: an element the model does not see is only counted as unconfirmed. An answer that stays unusable after
`figure_check.retries` asks again makes the page `not_run` with its code, and the ledger line `figures` is blocked as
`figure_check=<n>` with no figure judged: no page is skipped silently (R8). State in `loop-N/Rxx/figure_check.json` (per page
status, numbers and ids), resumed page by page; a validated vision role is required, and `run --retry-blocked` asks the blocked
pages again. The annex table of checks has one row (pages checked, pictures added, program elements not confirmed, pages not
checked). Cost: one vision call per page, measured on the relaunch of the 6MIG841 batch (see the ledger of plan 45). Limit: a
table or an equation drawn as an image that the script missed is added as a figure with `found_kind` naming what the model said,
since the table and equation steps work from the script's own list.

## Page roles check (preparation, before the search for pictures and tables, plan 46)

Owner, 2026-12-18: some reports open with a presentation page, some with a table of contents (titled `Table des matières` or
`Sommaire`), some with lists of figures and of tables, some begin directly on the first page of content, and one carries half a
page of contents above the text. Measured the same day on nine reports: the rules of the script (`front_pages.py`, `page_roles.py`:
marker words, a word count, the 40 first characters of a page) graded the presentation, contents or list page as content in four
of them. The owner ruled that no threshold decides where the content begins, so the local vision model decides. During the
preparation, `page_roles_check.py` shows the vision role the image of each page from page 1, with its text layer so that it can
copy a line exactly, and asks what the page is: `cover`, `version_signature`, `table_of_contents`, `list_of_figures`,
`list_of_tables` (a page may be several lists), `executive_summary` (only when headed as one: a plain `Sommaire` is a contents
page) or `content`. It stops at the first page it calls content, which is where the content begins; the grid decides whether an
executive summary is evaluated, the check only names the role. The roles of the model replace the ones of the script before the
page files are written and the elements are searched (a cover or a signature page is excluded, the other front pages need no
item); the script's roles are kept in `page_roles.json` of the report with the pages where the two differ. A content page that also
holds a contents block (half a page of contents then the text) is declared by the model with the first and last line of the block,
and the block is kept only when both lines are found in the page AND an independent second question, on the text of the block
alone, says it is a list of titles each followed by a page number: measured 2026-12-18, asked once, the model gave the first and
the last line of a whole page of ordinary text for two reports that have no contents, so a single declaration is never trusted.
The lines of a confirmed block are not sent to the language step. The check runs only on a real run whose vision role passed the
probe (`run_vision_probe` is now also called by `prepare`); otherwise the report keeps the roles of the script and `report_meta.json`
says `page_roles_check: not_applicable`, and a page the model could not answer after `page_roles_check.retries` asks again ends the
check as `not_run` with the roles of the script kept (R8: said, never silent). The prepare line of a report carries
`page_roles` (status, `first_content`, `pages_checked`, `changed`), numbers only.

## Technical review (step `review`, plan 44)

Between the audit and the assembly. The grader role reads the pages of each item, a section cut into chunks when it does
not fit the window, with only the checks that apply (`assets/review_checks.json`: equation, figure, theory, numerical
values, simulation, coherence, project management, in the owner's order). The vision role reviews each figure, table and
equation with every passage of the report that cites it (`figure_context.py`). A finding names an element of the item,
a verdict (sound, doubtful, wrong, unclear), a place and a note. A `wrong` finding whose place is not found on the pages
is dropped. The auditor role then agrees or disagrees with each remaining `wrong` finding. Only a confirmed problem takes
points: `review.penalty_share_per_problem` (0.2) of the value of the element it is charged to, never below 0
(`review_deductions.py`). A `transcription` fault the reviewer raises on an equation whose readers (MinerU2.5 and the second reader) verified it is overruled by the script before the auditor sees it and counted in `overruled` of `review.json`, since the pipeline's own reading of that equation was settled by them. The first real run is report-only (`review.apply_deductions` false): the points are shown in the
annex and `totals.json` (`review_deduction_points`, `total_after_review`) and the total does not move. The language
penalty is taken from the total after the review. Confirmed problems are drawn on the PDF (kind `review`); the grader then
writes a general text of 200 to 250 words from the stored reviews only (words counted by script, asked again with the
count named, never cut), the auditor says what to improve and the grader reworks it. State in `loop-N/R01/review.json`,
saved after each unit; a unit the model could not answer is `not_run` and blocks the ledger line `review` (`not_run=N`).
Each finding on a figure, a table or an equation names its `fault` (variable, unit, notation, sign, term, definition, transcription,
other) and a `wrong` one never says `none`; for an equation the prompt checks the transcription against the page image, the
definition of every variable, the units of both sides and the notation across the report. A confirmed problem on an element is
drawn on the rectangle of that element (a figure, a table, an equation) with a comment that names the fault and says what is
wrong; the auditor reads the paragraphs around an equation, not only its line. A unit is reviewed again when its inputs, its
prompt or the checks change, and elements on pages the owner excluded are not reviewed.

What the review gives the rest of the annex (plan 44 Tasks 2d, 5 and 8b, checked 2026-12-17). The review of a table gives the
"Non" of the table citation table: `sound` gives Oui, a `wrong` the auditor confirmed gives Non, and doubtful, unclear, not
confirmed or never reviewed leave the dash of the script (`ugs_assemble.review_table_verdicts`). A fourth validation table
follows the three citation tables, one row per equation of `equations.json`: numbered (read from the text layer or by the model),
explained with its variables identified, and text coherent with the equation, where Non in the last two columns is the model's
alone and a confirmed one (`equation_table_document`, `pdf_annex.render_equation_table`). `grade.json` stays the grader's own
file: the review never rewrites it, so the per-item numbers sit in `totals.json` under `review_items` (score before the review,
points taken, score after, equal to the score before in report-only mode). A review makes the model roles change five times
(chunks by the grader, elements by the vision role, confirmation by the auditor, then the text, its audit and its rework),
not the three the plan hoped for, because the text needs the confirmed reviews (`test_review_step`).

## Driver

`scripts/ugs_driver.py`, all subcommands take `--dry-run` and `--json` and print one JSON object per line.

| Subcommand | Does |
|---|---|
| `annex --work DIR --report R01 [--loop N] [--html FILE] [--dry-run]` | (owner, 2026-12-12) the annex of the corrected report is laid out from an HTML text that `assemble` now keeps in the loop folder (`loop-N/R01/annex.html`, with `annex.json`, the page where the annex starts and its page count). Edit `annex.html` in a text editor (tables, comments, wording; the page layout is PyMuPDF's HTML subset), then run this command: the annex pages are removed from a copy of `annotated.pdf`, the edited annex is laid out and appended, and the copy replaces the file only when it is whole. `--html` uses another file, which then becomes `annex.html`. No model call. Exit 2 when the report has no recorded annex (run `assemble` first) or the PDF is held open by a viewer. A new `assemble` rewrites `annex.html`, so edits are made after the last assemble |
| `prepare --reports DIR --rubric FILE --type T [--only R02,R07]` | ids and pages of every PDF, takes the rubric as written (JSON is validated, a Markdown or text grid with numbered sections is split by the code and every section keeps its exact text, an unnumbered or PDF rubric is restructured by the model, which may not remove a line), writes the rubric, its Markdown and the ledger. There is no confirmation step. Since 2026-12-06 the conversion checks each page before anything is graded: it compares the non-whitespace characters of the Markdown with those of the PDF page (`page_check.py`, thresholds `pages.char_ratio_min` 0.3 and `pages.char_ratio_max` 15, both measured on 95 real pages, `pages.char_check_min_pdf_chars`), then estimates the tokens of every page against the context window. A page whose table was read from an image by OCR (its text layer holds a few words and the table far more, as on a scanned table page of a real report), an excluded page and a page with few PDF characters are not compared. Three conversion faults found on a real report (owner, 2026-12-06) are repaired there: a merged table cell copied into every cell it spans by PyMuPDF (`to_markdown(fill_empty=False)`), a merged header cell copied into every column by pymupdf4llm (`md_tables.py` keeps the first copy of a header run, so a table of contents appeared four times), and a table written twice, once by the converter and once appended from the element (`ugs_tables.enrich_page_text` now replaces the converter block by the PDF table in place when `tables.min_word_overlap` of its words are already on the page). Repairing the table of contents also lets the declared figure and table counts be read from it, which corrected the element list (captions had been taken from the contents page). Each page outside the ratio prints a `step: page_check` JSON line and a `Warning:` line, each page over the window a `step: token_check` line, all kept in `report_meta.json` under `page_warnings`; they never stop the preparation, the run refuses the oversize pages itself (`preflight`) |
| `run --work DIR --reports DIR [--loop N] [--resume] [--only R01] [--steps a,b] [--retry-blocked] [--plain]` | runs the steps of every report in id order, resumable; `--plain` (owner, 2026-12-06) prints the progress lines of `auto` for a person at a terminal (`R01  step grade`, `R01  grade  I03`, what `--retry-blocked` reopened, the blocked lines with their reason and file, `Run finished`) instead of JSON lines, which stay the default for the launcher agent and are kept by `--json`; `--steps` runs only the named steps (an unknown or empty list is refused before any write); `--retry-blocked` (`ugs_retry.py`, owner, 2026-12-06) first reopens what the last run left blocked for a reason a rerun can lift: it removes the `not_run` grade records, the figure records holding a `not_run` criterion and the language pages that did not run, opens their ledger lines and opens the audit and assemble lines that depend on them (a reopened audit reopens the assemble, since an audit can regrade an item), then runs. A resume reuses every saved record, a `not_run` one included, so without the flag a block never lifts. A flagged audit disagreement stays flagged. One JSON line per report names what was reopened (ids and page numbers), and `--dry-run` prints the same plan and writes nothing |
| `preflight --work DIR [--reports DIR] [--only R01]` | (owner, 2026-12-06) checks in seconds, with no grading and no model call, that every page of every report fits the context window: the page text is counted with `loop-engineer/scripts/token_count.py` times its measured margin, against the window less the reply reserve less the largest grader prompt without pages. A page that does not fit refuses with exit 2, naming the report, the page and the numbers, since a page can be neither skipped nor cut without leaving out what the student wrote; it is almost always a badly converted page. `run` and `auto` do the same check before their first model call (one JSON line `step: preflight` and a `Pages checked` line). Cause found on a real report: PyMuPDF `to_markdown` copied the text of a merged table cell into every cell it spans (173024 characters for a 36 by 46 table of 5555), fixed with `fill_empty=False` in `figure_extract.py`; a work folder prepared before that fix must be prepared again |
| `run --work DIR --continue` | after a crash or a reboot: restarts the stopped run at its most recent state, with the arguments saved in `run_state.json` (plan 30). Refused with `--loop`, `--only`, `--steps` or `--reports`, and without that file; the audit resumes at the first item not audited, and an unreachable model is retried by the driver itself (`driver.unreachable_retries`, `driver.unreachable_pause_s`) |
| `batch --work DIR --loop N [--allow-third]` | spread of the totals against the calibration targets, opens the next loop when out of band |
| `elements --work DIR [--reports DIR] [--only R02,R03] [--dry-run]` | (plan 45, 2026-12-17) finds the figures, tables and logos of prepared reports again after the element finder was corrected, with the rules of the first search and without touching the page files: the search runs in a temporary folder and replaces `elements.json`, the figures folder and the element fields of `report_meta.json` only when the tables are exactly those of the first search, otherwise the report is refused by id and prepared again instead. A report whose element list changed has its `figures`, `review` and `assemble` lines reopened and its `figures.json` kept as `figures.before-refresh.json`. One JSON line per report: the old and new counts by type, `written`, the reopened labels. Exit 2 when a report was refused. Measured 2026-12-17 on the 6MIG841 work folder (prepared 2026-12-13): a new search differs from the stored table Markdown on all nine reports, so the command refuses all of them and that folder has to be prepared again (cause not found); the command is for a narrow fix on a folder prepared with the current code |
| `reopen --work DIR [--only R01,R02] [--dry-run]` | (2026-12-18) tries the current loop again for some reports: their `loop-N/Rxx` folder is moved to `loop-N.reopened/Rxx`, never deleted, and their ledger lines but `prepare` return to open; a name already taken in `loop-N.reopened` is a refusal |
| `status --work DIR` | ledger counts and the first open step |
| `equations --work DIR [--only R01] [--pages 13] [--check] [--dry-run]` | (owner, 2026-12-09, plan 44) makes the equations exact in the page text before the sections are located: they are listed from the math fonts of the PDF text layer (no model), the vision role transcribes each page's equations to LaTeX, and a transcription replaces the text-layer string only when it is sane, agrees with it and a second look agrees; otherwise the text-layer string stays and the equation is flagged `needs_review`. State in `R01/equations.json`, the original pages in `R01/equations_backup/`. `run` does this first; a page the model answers unusably is `not_run` and unchanged and the run goes on. Exit 1 when a page did not run. **Every equation is validated by an independent specialised model (owner, 2026-12-12)**: each equation is cropped from its PDF page by its rectangle (`equations.ocr_dpi`, `equations.ocr_pad_pt`) and MinerU2.5, the formula model of the `pdf2md` skill served by its llama-server, reads it (`formula_ocr.py`, `pdf2md_formula_worker.py` of the pdf2md skill, run by the `.venv-pdf2md` interpreter, which alone holds `mineru_vl_utils`; the server is started on the first equation and only the one this step started is stopped). The equation is `verified` when the MinerU reading agrees with the text layer or with the vision transcription at `equations.ocr_min_agreement`, and the page then says the MinerU reading; otherwise the text layer string stays and the equation is `needs_review`, with `ocr_latex` and `ocr_agreement` kept in `equations.json`. A page settled before the OCR existed is settled again from its original markdown. A missing environment, model or server stops the step with a named refusal (exit 2), never a silent skip. **MinerU and Ollama cannot share the card** (measured 2026-12-12 on R01: the Vulkan server died with `ErrorDeviceLost` beside a resident 35B model, and the worker, which skipped every crop it could not read, left the whole page unread with no error): the loaded Ollama models are unloaded (and named in a line) before the MinerU server starts, MinerU reads every page of the report first, the server is stopped before any model is asked again, and the worker exits 3 when every crop of a call raised. **A second independent reader (owner, 2026-12-12)**: a Qwen vision model reads each equation crop alone, on the resolver role `ugs-equation-reader` (`roles.equation_reader`; adopt it once with `model_resolver.py --adopt-role ugs-equation-reader <tag> --reason "..." --num-ctx N`, the tag is never named in the code). An equation is `verified` when `equations.min_confirmations` of the readers (MinerU, the second one; 1 by default, PROVISIONAL) agree with the text layer or the transcription at their own threshold (`equations.ocr_min_agreement`, `equations.qwen_min_agreement`); the page says the MinerU reading when MinerU agreed, else the second reader's; `qwen_latex`, `qwen_agreement` and `confirmed_by` are kept in `equations.json`. `equations.qwen_reader` false switches it off, and a role that is not adopted stops the step (`unadopted`). A page settled before the second reader existed is settled again. `--check` (owner, 2026-12-12) reads the equations back from the page files with no model and says, as numbers, how many stand there once as settled, how many are missing, changed or duplicated, how many picture marks remain on those pages and how many equations are still `needs_review` (text layer only, the LaTeX not confirmed); exit 1 when any is missing, changed or duplicated |
| `sections --work DIR --no-content R01:90-95` | (owner, 2026-12-12) says that pages hold no content to evaluate (an annex of screenshots): they become excluded pages of `report_meta.json` (reason `owner_no_content`), so the page counter, the language step and the review leave them alone, and what the loop folders kept for them is removed (language records, uncovered pages). Numbers only on stdout; `--dry-run` counts and writes nothing |
| `auto --reports DIR [--work DIR] [--type T] [--rubric FILE] [--ignore-gpu]` | the whole folder in one command (owner, 2026-11-28): checks the graphics card (another program than the model server is a refusal unless `--ignore-gpu`), prepares a new work folder (`--type` required then; the rubric defaults to `auto.rubric_name` in the reports folder), runs every report of the current loop, runs `batch`, then prints one `summary` line per report (total, maximum, percent, items not run). Without `--json` it prints plain progress lines for a person, stamped with the time: the card check, the preparation, each report, each step and each item, figure or page judged, every model-server retry, the calibration and the summary; with `--json` it prints the JSON lines instead. The same command resumes after a crash or a reboot. A batch out of band opens the next loop and stops; run the command again for that loop |

From `cmd`, the launcher `scripts/report-ugs-correction.bat` (help: `report-ugs-correction ?`) holds no logic: it finds the interpreter (this clone's `.venv-skills`, else the main clone's, never PATH) and calls `auto`:

```bat
report-ugs-correction "C:\path\to\reports" --work "C:\path\to\reports\_correction3"
```

Exit codes: 0 done, 1 a model step could not run (stop, resume later), 2 refusal, 3 batch out of band. Each `run` also writes `run_done.json` in the work folder when it ends (keys: `loop`, `exit_code`, `reports`, `open_steps`, `blocked_steps`, `stopped_at`), so a stopped session reads the outcome once. A third
loop needs `--allow-third` after the professor's answer.

## Loop 2 revises the correction (plans 47 and 48, owner 2026-12-18)

Loop 1 of a real batch of nine reports graded too severely (mean 77.75, spread 20.05, against the bands 83 to 93 and 2 to 6): the
grader saw only the pages of the section map, judged a picture by its title and was audited on the same pages. A loop 2 that grades
every item again with a neutral note reproduces the same verdicts, so from loop 2 (`revise.enabled`, `assets/ugs_config.json`) the
`grade` step revises the previous loop instead (`ugs_revise.py`, proven by `Test/test_ugs_revise.py` and `TestRevisionLoop` in
`Test/test_ugs_run.py`):

- An item with no loss (every element present, full points) is kept as it is. An item with a loss is revised, with the whole batch
  in its context (a table of every report by item, `score/max`, identifiers and numbers only) and the grid of this report.
- The reviser reads the section and `revise.page_margin` pages before and after it, then, for an element still not present, every
  page that fits, nearest first, and keeps the second pass only when its score is higher. The prompt (`prompts/revise_item.md`)
  says so. A section that does not fit keeps the loop 1 record with `revision_skipped`.
- A picture is judged by what it shows: the vision role writes a short description of each picture of each page
  (`prompts/picture_notes.md`, saved in `picture_notes.json` of the loop folder, one entry per picture marker), and the description
  joins the page text, so a quote of it is verified like any quote and the auditor reads the same text. A page with no image, with
  more pictures than `revise.max_pictures_per_page` or whose answers stay unusable is recorded as missing, never invented.
- More content than the item asks for never earns more points and never lowers another report; an element is present when the
  report meets the minimum.
- A changed record keeps the loop 1 record under `revised_from` (`revision` is `revised`, `unchanged` or `skipped`, `revision_pass` 1
  or 2). The audit step validates a revised record on the pages the reviser read and arbitrates a disagreement as above.
- The language and figures outputs of the previous loop are carried over (ledger note `carried`) when they are complete and the
  prepared file they depend on is not newer than them (`report_meta.json` for the language, the element list for the figures). A
  report prepared again (`prepare --only`) is therefore judged again.
- The review is never carried, because it is computed from the grade records that a revision changes. The review state of the
  previous loop only seeds it, and the fingerprint of each unit decides what is asked again: a unit whose item, pages and elements
  did not change costs no model call, a changed grade record is reviewed again, and a unit the new grade or pages no longer produce
  is dropped.
- The loop 2 run of a corrected method starts from `reopen` for the reports already run the old way.

Not proven here (R15): that the revision raises a real batch into its bands; the real check is the corrected loop 2 of the batch.

## Files

The work folder is `_correction/`, inside the reports folder. It holds `ids.json`, `rubric.json`, `rubric.md`,
`ledger.md`, `loop_state.json`, `vision_probe.json`, one folder per report with its pages, figures and model
images, and one folder per loop with the grades, language and figure results, annotations, totals, the
annotated PDF and the batch report. Every output path is resolved inside the work folder (R24).

## Models

Three roles, `ugs-grader`, `ugs-auditor` and `ugs-vision`, resolved by `model_resolver.py`; no tag is written
here. The owner adopts each once:
`model_resolver.py --adopt-role ugs-grader <tag> --reason "<measurement>"`, the same for the other two. A role
not adopted stops the step and names it. There is no fallback and no cloud grading. `vision_probe.py` measures
what the vision role reads on a figure of any kind (a chart, a Gantt chart, a CAD or PCB view, a photo) before
figures are graded, and always writes a reason; a failed probe leaves the model-judged figure criteria `not_run`,
it does not stop the run. Any figure of a report is classified into one schema kind: `chart` (curves, bars, budget
charts, S-curves), `gantt`, `diagram` (UML, SysML, architectures, block diagrams, breakdown structures),
`flowchart` (flowcharts, logigrams, activity diagrams), `technical_drawing` (2D CAD, PCB, mechanical drawings), `circuit`
(electrical or electronic circuits and schematics), `cad_3d` (3D models and renderings), `console` (text printed by a
program: a console or terminal output, a log, a code listing), `photo`, or `table` (a grid of rows and columns, such as a
budget or a timesheet), `other` (a Kanban board). A Simulink or MATLAB scope window with curves is a `chart` and a Simulink
model is a `diagram`. A titled figure that the grid rule of the preparation read as a table (`title_kind_mismatch:
"table_titled_figure"`, source `script`) is cleared when the vision model names one of `extraction.vision_veto_kinds` of
`figure_criteria.json` (`chart`, `diagram`, `flowchart`, `technical_drawing`, `circuit`, `cad_3d`, `console`, `photo`; never
`table`, `gantt` or `other`): the record keeps `title_kind_script_flag` and `title_kind_cleared_by: "vision"` and the figure
is judged on its own kind (owner, 2026-12-07, plan 40; measured on the real model: the confirmed tables of the first R01 are
named `table`, except one named `gantt` and one `other`). The kind decides which criteria are
judged: axes and legend only for a chart, arrows and signals for a diagram or a flowchart, the general criteria
(caption, resolution, text size, citation) for every kind. A figure call is answered under a per-figure schema
(`ugs_figures.figure_item_schema`) that forces every sent criterion exactly once by id, so an answer omitting one
is refused and asked again, and a criterion that does not apply to the named kind is `not_applicable` whatever
the answer holds (never `no_answer`; measured 2026-11-28 on R01, the 8 `no_answer` figures were omitted criteria
accepted by a subset-tolerant schema, not vision failures). The words a professor writes as the expected kind
(`UML`, `Kanban`, `S-curve`, ...) are mapped to these kinds by `vision.kind_aliases` of the configuration.

The token count that checks a prompt against the window waits `driver.count_timeout_s` seconds (measured
2026-11-15: prefill runs near 130 tokens per second on a CPU-heavy split, so a prompt above about 1000 tokens
needs more than a few seconds). Every model call also writes a `start` record, an attempt record with its token
counts and, on a failure, a `failed` record to the bridge log, from `ugs_bridge.py` in the schema that
`collect_local.py` of `rt-observe` reads (the same log `ollama_bridge.py` writes), so the dashboard shows the
role, its window and its tokens, and Rex wakes while a role generates. The log never holds a prompt, a reply
or an error text.

## Scripts

`ugs_driver.py` (command line), `ugs_run.py` (the steps of one report), `ugs_ledger.py` (the step ledger),
`ugs_grade.py`, `ugs_audit.py`, `ugs_retry.py` (`run --retry-blocked`), `ugs_blocked.py` (the lines under a `failed` or `blocked` report in the `auto` output: the blocked ledger line, its code, why and which file, from `assets/blocked_reasons.json`), `ugs_language.py`, `ugs_figures.py`, `ugs_assemble.py` (one module per step),
`ugs_bridge.py` (the model call, reusing the bridge helpers of `loop-engineer`), `ugs_text.py`, `ugs_config.py`,
`report_prepare.py`, `rubric_check.py`, `grade_total.py`, `batch_stats.py`, `ref_check.py`, `pdf_annotate.py`,
`pdf_annex.py`, `vision_probe.py`, `crossref_checks.py`, `front_pages.py`, `front_matter.py`, `count_check.py`,
`count_loop.py`, `table_image.py`, `reference_table.py`, `citation_table.py`, `sentence_split.py`, `page_cut.py`, `language_count.py`, `page_coverage.py`. Each has an offline test in `scripts/Test/`.

## Recomputing a score (plan 29)

Anyone can recompute every section score and the final score from a JSON file of element verdicts, with the same
functions the grade step uses, and the run stops before writing the annotated PDF when a stored score is not
reproduced (`score_not_reproduced`). The input is `grade.json` itself or a hand-written file of the same shape:

```bash
python .claude/skills/work-ugs-audit/scripts/grade_total.py rubric.json my_grade.json --recompute --json
python .claude/skills/work-ugs-audit/scripts/grade_total.py rubric.json my_grade.json --recompute --write out.json --yes
```

```json
{"report_id": "R01", "items": [{"item_id": "I01", "status": "rated",
  "elements": [{"id": "E1", "verdict": "present"}, {"id": "E2", "verdict": "present"},
               {"id": "E3", "verdict": "present"}, {"id": "E4", "verdict": "partial"}]}]}
```

Exit 0 when every stored score matches (or none is stored), 1 on a mismatch, 2 on a refusal (an unknown verdict, an element
count or id set that differs from the rubric's elements of the item). An item with no elements keeps its stored score and is
reported `not_recomputed`; elements with no stored score are reported `no_stored_score`. `--write` names a new file and
writes only with `--yes`.

The recomputation trusts the stored `effective` and `verified` fields of each element: a hand edit of both passes the
check. It guards against a stored score that disagrees with its elements, not against edited elements; the rubric's
checklist is the protection against an element the model invents. A mismatch stops the run with `score_not_reproduced`,
whose message names the remedy: rerun the section scores with `grade_total.py RUBRIC GRADE --recompute --write OUT --yes`,
then rerun assemble on OUT.

**Two sets of settings (Issue #154).** `assets/ugs_config.json` is the default, on Ollama with one model at a time.
`assets/ugs_config.rtx8000.json` is the set for the fast engines of `opt-local-vram-llm`: every model stays on the card,
and the texts of the review are brought to the right length (six values differ). The dashboard writes
its name in `config\ugs_config.json`, in the folder named by `RT_ENGINE_HOME`, once the grading roles have their model.
The scripts follow that file when it exists, else the default. With models of the engines, start their set first and set `RT_OLLAMA_URL` to the address of the gateway in the
window of the grading: the resolver and the bridge then ask that server. Proven by `test_settings_choice.py` and
`test_two_models_loaded.py`.

**Corrections for everybody, on Ollama too**: the whole report is graded (`grade.whole_report`), the run never stops for a
question (`sections.wait_for_owner` is false), a figure answer that is incomplete is asked again with the missing
criteria named, and an item that does not fit the window of the auditor is read in parts. Each value keeps its reason in
the configuration file.

## Limits

- Measured 2026-11-25 on two real reports: the titled figure and table numbers matched their lists, but a scanned
  page and a Simulink diagram, both without a title, were taken for untitled tables by the grid rule. They count
  nowhere and are listed as untitled; read them in `figures/untitled/`.
- The front pages are found from their headings; a list of figures whose heading sits mid-page is read from the
  contents pages that hold it. A front page the code does not know is passed through until the first body page.
- Local models only, so the quality of a grade is that of the adopted models. The audit and the batch
  calibration exist to expose a spread, not to remove it; the professor decides.
- The marker sentence test proves a sentence of a report never reaches an output or the ledger; it does not
  prove the models grade correctly.
- Reports are read from PDF text. `prepare` lists the pages that have no text layer (a scan) as empty pages;
  it does not read them from their pixels.
