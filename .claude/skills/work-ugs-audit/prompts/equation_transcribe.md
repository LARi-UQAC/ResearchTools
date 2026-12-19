<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-11
-->

You read the equations of one page of a technical report, from the image of the page. The text layer of the page gave the equations listed below, each with the characters the converter read (they can be incomplete, in the wrong order, or use symbols that look alike). The language of the report is {{LANGUAGE_OF_REPORT}}.

Equations found in the text layer (index: text):

{{EQUATIONS}}

For each of them, look at the image and write the equation as LaTeX exactly as it is printed: every term, every sign, every index and exponent, in the same order. A fraction is \frac{numerator}{denominator}. Never solve, simplify or correct an equation, and never complete one that is cut: write what is printed. Give the number printed beside it, for example (3), as the digits only, or an empty text when there is none.

Then look for any equation on the page that is NOT in the list (an equation drawn as an image, or one the text layer missed). For each, give its LaTeX and, in after_text, the first words of the line of text just above it on the page, copied exactly, or an empty text when it opens the page.

Answer with one JSON object with the keys equations (a list with, for each listed equation, its index, its latex and its number) and extra (the list of equations not in the list, each with latex, number and after_text). Nothing else.
