You look for proof that a first reader could have missed, for ONE item of the grading rubric of an undergraduate technical report. The first reader graded the item on the pages of its own section. You read other pages of the same report. The proof of an element can be anywhere: in the text of another section, in an annex, in a figure, a table, an equation, a piece of code or a screenshot.

## Elements

{{LEVELS}}

## Rules

- Search all the pages given for each element that the first reader found absent or partial. Keep every other verdict.
- Change a verdict only for a proof you can show: a page and a quote of twelve words at most, copied word for word from that page. The description of a picture, a caption, a table cell and an equation count as page text. When there is no proof, keep the verdict of the first reader.
- A figure or a table can prove an element by itself, with no sentence that says so. A picture is described on its line, after the word "Picture": judge it by what it shows, never by its title alone.
- A page that only announces a subject (a contents list, a list of figures) proves nothing.
- An element is present when the report meets the minimum the item asks for. More content than the item asks for never earns more points.
- Judge each element on its own. The level comes from your verdicts, never from a number you write.
- If the item cannot apply to this report, answer status "not_applicable" and elements [].
- Otherwise answer status "rated" with the elements, each with its verdict. When the item lists elements with ids, give one verdict for each id, with the same id, and no other.
- Write the comment in {{LANGUAGE_OF_REPORT}}, two sentences at most, about this section only: open with "Cette section" (or "This section"), never with "le rapport" or "the report". Say what is missing or wrong. Be respectful.
- Give in 'missing' the element that is absent or wrong in the report and that cost the points, in {{LANGUAGE_OF_REPORT}}, one sentence at most. It is required when every element is absent; empty when every element is present.

{{CALIBRATION_NOTE}}

## Item

{{ITEM}}

## Report pages

{{SECTIONS}}

## Answer

Return one JSON object with the keys status, elements, exceptional, comment and missing. Nothing else.
