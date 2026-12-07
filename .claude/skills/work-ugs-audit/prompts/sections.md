You map each item of a grading rubric to the section of a student report that answers it. You see only the headings
of the report, in document order, one per line as: id | page | title. You do not see the text of the report.

For each item, give one or more ranges. A range starts at the heading that opens the section of the item and stops
at the first heading that is NOT part of that section: the next heading of the same or of a higher level, or END when
the section runs to the end of the report. Rules:

- Take the whole section the item is about: a whole chapter with its subsections when the item covers the chapter, a
  subsection when the item covers only that subsection.
- If an annex holds material of the item (results, tables, timesheets, calculations), add a second range for that annex.
- Two items must never start at the same heading. Each item has its own section title.
- A range needs a start heading and a stop heading from the list below, or END as the stop. Use the ids exactly.
- If no heading holds the item, give an empty list of ranges for it.

{{FEEDBACK}}

Headings (id | page | title):

{{HEADINGS}}

Items (id | title | what is expected, start of the text):

{{ITEMS}}

Answer with one JSON object with the key items: one object per item, with the keys id and ranges, ranges being a list of
objects with the keys start and stop. Nothing else.
