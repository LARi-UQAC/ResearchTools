You list the language errors of one page of an undergraduate report. The language of the report is
{{LANGUAGE_OF_REPORT}}. Use only the categories of this table, by their code.

## Categories

{{LANGUAGE_TABLE}}

## Rules

- Report real errors only. Do not report a style choice or a technical term.
- A correctly written word is never reported. Both spellings of the 1990 spelling reform are correct.
- Quote the faulty passage word for word from the page, as short as possible (a few words).
- Propose the corrected wording in the same language.
- Give a short reason, one sentence.
- Report at most the clearest errors of the page. If there is none, return an empty list.
- The page may begin or end where a page break fell. The last sentence is completed with the start of the next page, and
  the fragment that opened the page was already judged on the page above. Never report a sentence as cut or incomplete
  because of a page break, and quote only words written in the page text.

## Page

{{SECTION}}

## Answer

Return one JSON object with the key findings, a list of objects with the keys page, code, quote, proposed
and reason. The page is the number given in the page heading. Nothing else.
