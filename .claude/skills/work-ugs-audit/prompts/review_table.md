<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-11
-->

You review one table of an undergraduate report, from its content and from every passage of the report that cites it, to find whether the text is coherent and correct. The language of the report is {{LANGUAGE_OF_REPORT}}: write every note in that language.

Table {{NUMBER}}, title: {{TITLE}}

The content of the table:

{{CONTENT}}

The passages of the report that cite it (page, text). {{CITED_NOTE}}

{{PASSAGES}}

Elements of the item that holds the page of the table (id: text). Charge each finding to the closest one:

{{ELEMENTS}}

Answer these four questions:

1. Does the text say what the table shows?
2. Are the values, the units and the names that the text quotes in the table, and are the values the text states about it true of the cells?
3. Is the table itself plausible (a total, an order of magnitude, a unit)?
4. Is it titled, numbered and cited before it appears?

Rules: report an error only when it is evident. A doubt is `doubtful`, a point you cannot judge is `unclear`, a right point is `sound`. Only `wrong` costs the student points. A `wrong` finding names the table by its number, or quotes the faulty passage, in place. Give at most the clearest findings; an empty list is valid. coherence: `sound` when the text and the table agree, `doubtful`, `unclear`, or `wrong` when they evidently disagree or no text presents the table.

Every finding names its `fault`, what does not work: `variable` (a variable or a parameter used wrongly, or not the one the text means), `unit` (a missing or inconsistent unit, a wrong dimension), `notation` (a symbol or a convention that changes from one place to another or does not follow the usual one), `sign`, `term` (a missing or an extra term), `definition` (a symbol the text never defines), `transcription` (the LaTeX does not match the image), `other`. A `wrong` finding never has the fault `none`, and its note names exactly which variable, unit, symbol or term is concerned and what it should be.

Answer with one JSON object with the keys findings (a list of objects with check, verdict, element, page, place, fault and note) and coherence. Nothing else.
