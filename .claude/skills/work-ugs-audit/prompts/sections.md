<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-07
-->

You find the section of a student report that answers one item of a grading rubric. You see only the headings of the
report, in document order, one per line as: id | pages of its section | title :: the start of the text under it. The title
is indented by its depth: a chapter is not indented and its subsections are indented under it. You do not see the rest
of the report.

Give the id of the heading that opens the section the item is about. The section of a heading runs over the pages
shown on its line, with all its subsections. Rules:

- Take the heading whose section holds the item: the chapter when the item covers the whole chapter, a subsection
  when the item covers only that subsection. Do not take a chapter that is far larger than the item.
- If the item is treated in several places (several subsections, or an annex that holds its results, tables, timesheets
  or calculations), give every one of these headings. A heading already includes its own subsections, so never give a
  chapter together with one of its subsections.
- Another item has its own heading: never give a heading that another item already holds.
- Use the ids exactly as listed. If no heading holds the item, give an empty list.

{{FEEDBACK}}

Headings (id | pages | title :: start of its text):

{{HEADINGS}}

Item (id | title | what is expected, start of the text):

{{ITEM}}

Answer with one JSON object with the key starts: the list of heading ids. Nothing else.
