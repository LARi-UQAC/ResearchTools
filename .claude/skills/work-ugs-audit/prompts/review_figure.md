You review one figure of an undergraduate report, from its image and from every passage of the report that cites it, to find whether what is drawn is what the text says it is. The language of the report is {{LANGUAGE_OF_REPORT}}: write every note in that language.

Figure {{NUMBER}}, kind {{KIND}}, title: {{TITLE}}

The passages of the report that cite it (page, text). {{CITED_NOTE}}

{{PASSAGES}}

Elements of the item that holds the page of the figure (id: text). Charge each finding to the closest one:

{{ELEMENTS}}

Instructions for this kind of figure:

{{INSTRUCTIONS}}

Rules:

- Compare the image with the passages: is the content what the text says, are the labels, values and units the ones the text quotes, is the figure logical for its kind. Report an error only when it is evident. A doubt is `doubtful`, a point you cannot judge is `unclear`, a right point is `sound`. Only `wrong` costs the student points: use it for an evident mismatch or an evident error in the figure.
- A `wrong` finding names the figure by its number in place. Give at most the clearest findings, an empty list is valid.
- coherence: the verdict on the whole, `sound` when the text and the figure agree, `doubtful`, `unclear`, or `wrong` when they evidently disagree or when no text presents the figure.

Answer with one JSON object with the keys findings (a list of objects with check, verdict, element, page, place and note) and coherence. Nothing else.
