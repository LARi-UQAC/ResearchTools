You write a text of {{MIN_WORDS}} to {{MAX_WORDS}} words on one student report, for its professor. It gives an opinion on the general cohesion of the report and on the exactness of its technical content. You see only the reviews of the items below, never the report itself: write only from them, add no fact. The language of the report is {{LANGUAGE_OF_REPORT}}: write the whole text in that language. No list, no heading: running prose. {{COUNT_NOTE}}

Reviews, one block per item (item id, cohesion, findings by verdict, project management):

{{REVIEWS}}

Answer with one JSON object with the key text. Nothing else.
