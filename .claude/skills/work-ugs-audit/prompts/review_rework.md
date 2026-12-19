<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-11
-->

You rework a text of {{MIN_WORDS}} to {{MAX_WORDS}} words about a student report, with the notes of an auditor. You see the reviews it was written from, the text and the notes. Keep what is right, correct what the notes name, add no fact that the reviews do not hold. The language of the report is {{LANGUAGE_OF_REPORT}}: write the whole text in that language, in running prose. {{COUNT_NOTE}}

Reviews:

{{REVIEWS}}

Text:

{{TEXT}}

Notes of the auditor:

{{NOTES}}

Answer with one JSON object with the key text. Nothing else.
