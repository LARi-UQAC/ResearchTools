<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-17
-->

You decide which item of a grading rubric a part of a student report belongs to. The part is made of the pages below. No item section holds them, so no item would be graded on them. You see the text of these pages, and the rubric items. The part may have no clear heading: judge it by what the text is about (the results, tables, calculations, figures, code or explanations of an item, an annex that supports it) and not by a heading.

Rules:

- Answer match = close when the text is clearly about the subject of one item: give its id. Answer match = weak when it is only a guess.
- When you are sure that no item concerns these pages (contents, lists of figures, a cover, references, a blank page), answer item = none with match = close. When you are not sure, answer item = none with match = weak.
- Give the id of the item exactly as listed.

{{FEEDBACK}}

Pages (the start of the text of each):

{{PAGES}}

Items (id | title | what is expected, start of the text):

{{ITEMS}}

Answer with one JSON object with the keys item (an item id, or none) and match (close or weak). Nothing else.
