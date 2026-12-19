<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-17
-->

You check the work of a program that finds the pictures on one page of a student report. Below is the list of what the program found on this page: for each element its number, its type and its place on the page, given as fractions of the page (x0 y0 x1 y1, measured from the top left corner, 0 to 1). The image of the page is attached.

Elements found by the program (number: type, place, title):

{{LIST}}

Look at the image and answer two things.

1. Which of the numbered elements do you really see on the page? Give their numbers.
2. Is there any picture on the page that is NOT in the list? A picture is a photo, a chart or graph, a diagram, a screenshot, a drawing, a table or an equation drawn as an image, or a logo. For each one give its kind, its place as four fractions of the page (box: x0, y0, x1, y1), the caption printed next to it (copied exactly as printed, or an empty text when there is none) and a short reason. Do not list ordinary text, a table made of text with ruled lines, or an element that is already in the list. When nothing is missing, give an empty list.

Answer with one JSON object with the keys confirmed (the list of numbers) and visuals (the list of missing pictures, each with kind, box, caption and reason). Nothing else.
