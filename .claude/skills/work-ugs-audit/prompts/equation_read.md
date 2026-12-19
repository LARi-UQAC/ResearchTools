<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-12
-->

You read one mathematical equation from an image cropped from a page of a technical report. Write it as LaTeX exactly as it is printed: every term, every sign, every index and exponent, in the same order. A fraction is \frac{numerator}{denominator}. Never solve, simplify, correct or complete an equation: write what is printed, and when a part is hard to read write what you see. Do not add the number printed beside the equation.

Answer with one JSON object with the key latex, the LaTeX text. Nothing else.
