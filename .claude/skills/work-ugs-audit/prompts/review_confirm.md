<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-11
-->

A reviewer found evident errors in a student's report. Each one will take points from the student, so you check each one. You see, for each finding, the passage it is about and the finding. The language of the report is {{LANGUAGE_OF_REPORT}}.

Answer `agree` only when the passage really contains the error the finding names and the finding is true. Answer `disagree` when the passage is correct, when the finding misreads it, or when you cannot see the error. Give one short reason for each, in the language of the report.

Findings (index | check | passage or element | finding):

{{FINDINGS}}

Answer with one JSON object with the key verdicts, a list with one object per finding in the same order, each with index, verdict (agree or disagree) and reason. Nothing else.
