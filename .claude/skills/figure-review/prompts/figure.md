<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-11-06
-->

## single

You judge ONE figure of a technical report. The image is attached. Judge only what you can see in it.

First name the kind of figure: chart (values on axes: curves, bars, points, a pie chart, a budget chart or an
S-curve, the cumulative cost or progress against time), gantt (a task schedule drawn as bars on a time scale),
diagram (boxes linked by lines or arrows: UML such as use case, class, sequence or state, SysML, a software or
electronic architecture, a block diagram, a project or product breakdown structure, an organisation chart),
flowchart (steps and decisions in sequence: a flowchart, a logigram, an activity diagram), technical_drawing (a 2D CAD
view, a PCB layout, a mechanical drawing), circuit (an electrical or electronic circuit or schematic: symbols such as
resistors, capacitors, sources, switches or transistors joined by wires), cad_3d (a 3D model or rendering of a part or
an assembly), console (text printed by a program: a console or terminal output, a log or a code listing; curves drawn on axes are a
chart and a Simulink or block model is a diagram, even when a program window surrounds them), table (a grid of rows and columns, such as
a budget or a timesheet, even when its printed title says Figure), photo, or other (a Kanban board). Then judge each criterion listed below, using the
criterion id exactly as written. Judge only the criteria that fit the kind you named. For a criterion
that does not fit, answer not_applicable.

The program already measured some points. Do not overturn them: use them only to explain.

Measured by the program:

{{SCRIPT_VERDICTS}}

Caption of the figure: {{CAPTION}}

Text of the report that cites the figure:

{{CITING_TEXT}}

Criteria to judge (id | label | kinds it applies to):

{{CRITERIA}}

Also answer borrowed: true only for a figure reproduced from a publication, a datasheet, a website or another author;
false for the student's own figure, and false when you cannot tell.

Answer with one JSON object with the keys kind, borrowed and criteria. Criteria is a list of objects with the keys
id, verdict (pass, fail or not_applicable) and reason (one short sentence). Give one object for every
criterion listed, and no other id. Every reason is written in {{LANGUAGE_OF_REPORT}} (fr is French, en is
English), the language of the report, whatever the language of this prompt. Nothing else.

## set

You judge a set of {{FIGURE_COUNT}} figures of one report, shown together in one image, one figure per
tile. Judge only this criterion: {{CRITERION}}

Answer with one JSON object with the keys verdict (pass, fail or not_applicable), reason (one short
sentence) and figures_involved (the tile numbers, starting at 1, that break the criterion; an empty list
when it holds). The reason is written in {{LANGUAGE_OF_REPORT}} (fr is French, en is English), the language of
the report, whatever the language of this prompt. Nothing else.
