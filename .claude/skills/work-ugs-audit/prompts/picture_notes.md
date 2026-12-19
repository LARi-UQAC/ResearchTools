<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-18
-->

You describe the pictures of ONE page of an undergraduate technical report, from the image of the page. The text of the page
shows {{PICTURE_COUNT}} picture markers, so the page holds {{PICTURE_COUNT}} pictures, page {{PAGE_NUMBER}} of the report.

Give one entry for each picture, in the order of the page, from top to bottom and then from left to right. Two pictures
printed side by side or one above the other are two entries, never one.

For each picture give:

- kind: photo, chart, block_diagram (boxes joined by arrows that show the parts of a system and how they are connected),
  flowchart (steps and decision diamonds), uml_diagram (classes or modules), screenshot (a window or a terminal), drawing,
  table_image, equation_image, logo, or other. Judge the kind by what the picture shows, never by a title printed near it.
- description: at most forty words. Say what it shows and copy the labels you can read in it, word for word, such as the
  names of the boxes of a diagram, the words of a terminal line or the caption printed under it.

Answer with one JSON object with the key pictures, the list of entries. Nothing else.
