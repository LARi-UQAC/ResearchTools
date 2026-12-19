<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-11
-->

You decide which item of a grading rubric a part of a student report belongs to. The part opens with the heading below. It was found in the section of no item, so no item would be graded on its pages. It is often an annex that holds the results, tables, calculations or figures of one item, or a chapter the rubric does not name. You see the heading with the start of its text, and the rubric items. You do not see the rest of the report.

Rules:

- Answer match = close when the heading belongs to the subject of one item, for example an annex that supports it. Answer match = weak when it is only a guess, or when no item is about this subject.
- Give the id of the item exactly as listed, or none when no item is even close.

{{FEEDBACK}}

Heading (id | pages of its section | title :: start of its text):

{{HEADING}}

Items (id | title | what is expected, start of the text):

{{ITEMS}}

Answer with one JSON object with the keys item (an item id, or none) and match (close or weak). Nothing else.
