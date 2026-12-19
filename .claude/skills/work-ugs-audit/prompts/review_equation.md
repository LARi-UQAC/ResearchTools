<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-11
-->

You review one equation of an undergraduate report, from its image, its LaTeX and the text that accompanies it, to find the potential errors: is the text coherent and correct. The language of the report is {{LANGUAGE_OF_REPORT}}: write every note in that language.

Equation {{NUMBER}} (printed number, empty when none) on page {{PAGE}}, status {{STATUS}}. {{STATUS_NOTE}}

LaTeX or text-layer string of the equation: {{EQUATION}}

The paragraph before it, the paragraph after it and the passages that cite it:

{{PASSAGES}}

Elements of the item that holds the page of the equation (id: text). Charge each finding to the closest one:

{{ELEMENTS}}

Check the equation on these points, one by one, and report each point that fails:

1. Transcription: does the LaTeX or the string above match the image of the page? If not, the fault is `transcription` and the note says which term differs.
2. Variables and parameters: is every symbol of the equation defined in the text, with its meaning, and does no definition name a symbol that is not in the equation? Is a variable used with the same meaning as elsewhere in the report? Answer `explained`: yes, no or unclear.
3. Units: does each variable carry a unit, and are the units of both sides consistent (a dimensional check)? Name the unit that is missing or wrong.
4. Notation: is the notation the same as in the rest of the report (the same symbol for the same quantity, the usual one for the field)?
5. The equation itself: a sign, a missing or extra term, a limiting case.
6. Is it numbered and cited before it appears?

Rules: report an error only when it is evident. A doubt is `doubtful`, a point you cannot judge is `unclear`, a right point is `sound`. Only `wrong` costs the student points. A `wrong` finding names the equation by its number or its place in place. Give at most the clearest findings; an empty list is valid.

Every finding names its `fault`, what does not work: `variable` (a variable or a parameter used wrongly, or not the one the text means), `unit` (a missing or inconsistent unit, a wrong dimension), `notation` (a symbol or a convention that changes from one place to another or does not follow the usual one), `sign`, `term` (a missing or an extra term), `definition` (a symbol the text never defines), `transcription` (the LaTeX does not match the image), `other`. A `wrong` finding never has the fault `none`, and its note names exactly which variable, unit, symbol or term is concerned and what it should be. The place of a finding on this equation is its `[equation p<N> #<k>]` line.

Answer with one JSON object with the keys findings (a list of objects with check, verdict, element, page, place, fault and note), coherence (sound, doubtful, unclear or wrong) and explained (yes, no or unclear). Nothing else.
