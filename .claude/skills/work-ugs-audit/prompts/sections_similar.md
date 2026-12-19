<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-07
-->

You find the section of a student report that is the closest in meaning to one item of a grading rubric. The first search found no section for this item, or only a section that another item already holds. The student may have used other words than the rubric: "Mise en contexte" for an introduction, "Sommaire" for a summary, "Analyse des resultats" for a discussion. You see only the headings that are still free, in document order, one per line as: id | pages of its section | title :: the start of the text under it. The title is indented by its depth. You do not see the rest of the report.

Choose the free heading whose section is the most similar to what the item expects, by meaning and not by exact words. The section of a heading runs over the pages shown on its line, with all its subsections. Rules:

- Answer match = close when the heading treats the same subject as the item, even under another title or as a subsection of a larger chapter. Answer match = weak when it is only a guess, or when no free heading is about this subject.
- If the item is treated in several places (several subsections, or an annex that holds its results, tables or calculations), give every one of these headings. Never give a chapter together with one of its subsections.
- Use the ids exactly as listed. Give an empty list when no free heading is even close.

{{FEEDBACK}}

Free headings (id | pages | title :: start of its text):

{{HEADINGS}}

Item (id | title | what is expected, start of the text):

{{ITEM}}

Answer with one JSON object with the keys starts (the list of heading ids) and match (close or weak). Nothing else.
