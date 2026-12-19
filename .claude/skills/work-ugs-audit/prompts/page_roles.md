<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-18
-->

You look at one page of a student report. It is one of the first pages of the report, and the image of the page is attached. The text layer of the page, read by a program, is given below only so that you can copy a line exactly. Say what the page is.

Roles (give every role that applies to the whole page):
- cover: the title or presentation page of the report (title, course, names, date, logo), with no part of the report itself.
- version_signature: a page of versions, revisions or signatures, with no part of the report itself.
- table_of_contents: a list of the sections of the report with their page numbers. A page headed only "Sommaire", "Table des matières" or "Contents" is a table of contents.
- list_of_figures: a list of the figures of the report with their page numbers.
- list_of_tables: a list of the tables of the report with their page numbers. One page can be both a list of figures and a list of tables.
- executive_summary: a summary of the whole report, headed as an executive summary ("Sommaire exécutif", "Résumé exécutif", "Executive summary"). A plain "Sommaire" is a table of contents, never an executive summary.
- content: the report itself, whatever its first words: introduction, theory, method, results, any text written by the student. A page that holds some lines of contents AND the beginning of the report is content.

Then answer contents_block_present: true only when the page is content AND part of it is a printed table of contents or a list of figures or tables, that is a list of section or figure titles each followed by a page number (for example half a page of contents above the beginning of the report). Ordinary text, a list of ideas, a list of steps or a table of results is not a contents block. When contents_block_present is true, give the first line and the last line of that list, each copied exactly from the text layer below. In every other case contents_block_present is false and the two lines are empty texts.

Text layer of the page:

{{TEXT}}

Answer with one JSON object with the keys roles (a list), contents_block_present, contents_first_line and contents_last_line. Nothing else.
