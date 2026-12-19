<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-11-06
-->

Look at the figure in the image. It can be any kind of figure of a technical or project report: a chart, a Gantt
chart, a diagram, a flowchart, a technical drawing, an electrical circuit, a 3D CAD view, a console output, a
photo or something else.

Return one JSON object with these keys and nothing else:

- figure_kind: the kind of the figure, one of chart, gantt, diagram, flowchart, technical_drawing, circuit, cad_3d, console, table, photo, other.
  chart: values drawn on axes, including a bar chart, a pie chart, a budget chart and an S-curve (a cumulative
  curve of cost or progress against time). gantt: tasks drawn as bars on a time scale. diagram: boxes linked by
  lines or arrows, including UML (use case, class, sequence, state), SysML, a software or electronic architecture,
  a block diagram, a project or product breakdown structure (PBS, WBS) and an organisation chart. flowchart: steps
  and decisions in sequence, including a logigram and an activity diagram. technical_drawing: a 2D CAD view, a PCB
  layout or a mechanical drawing. circuit: an electrical or electronic circuit or schematic (symbols such as resistors,
  capacitors, sources, switches, transistors joined by wires). cad_3d: a 3D model or rendering of a part or an
  assembly. console: text printed by a program, such as a console or terminal output, a log or a code listing; curves
  drawn on axes are a chart and a Simulink or block model is a diagram, even when a program window surrounds them. table: a grid of rows and columns, such as a budget or a
  timesheet, even when its printed title says Figure. photo: a photograph. other: anything else, including a Kanban
  board.
- visible_text: the list of the words and short phrases printed on the figure (titles, labels, legend entries,
  task names, column headings, part names), each copied exactly as written. Use an empty list when nothing is
  printed.
