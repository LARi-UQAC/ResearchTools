---
name: engineering-standards
description: Find, cite and justify the standards and laws (CSA, IEC, IP codes, IEEE, ICES, Loi 25) of an engineering contract or report. Use when a soumission, devis, offre de service or project plan needs its standards and laws section, when a report already cites standards or laws (normes CSA, norme Z432, IEC 60529, IP65, IEEE 1584, ICES-003, Loi 25, RLRQ c. P-39.1, Code civil du Québec, LégisQuébec) that must be checked for existence, current edition and scope, or when missing or unnecessary ones must be identified and justified. Writes one evidence JSON per standard or law (Préface / Portée, related products, the law articles that concern the project), the BibTeX in legal citation format for laws, the \cite{} calls and tables of required and not-required references; never downloads a standard's PDF. Not for scientific references, which belong to the scopus skill.
---
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-12-10
-->

# engineering-standards

Standards and laws for **engineering contracts**: what applies to the work, cited correctly,
each one justified, and each examined-but-rejected one justified too. Two kinds of
reference: `standard` (CSA below; IEC with the IP codes, IEEE and ISED's ICES in section
Other standards bodies) and `law` (LégisQuébec, section Laws). This is a requirement
of engineering contracts, separate from scientific references (the `scopus` skill and its
approved-publisher list do not apply here). It is the standards part of a submission built
with the `project-plan` skill.

## What the catalogue gives, and what it does not

Measured 2026-12-10 on the CSA catalogue (`https://store.csastandards.org/fr/store/`), public,
no login:

- designation, title, languages, publication year, publisher, page counts;
- edition history with status (`En vigueur` = current, `Retirée` = withdrawn);
- the **Préface / Portée** text, which states what the standard covers and excludes;
- the **Produits connexes** (related products), the way to find the neighbouring standards.

The full text is NOT available as a file: CSA OnDemand (UQAC subscription) shows a standard
in a protected web viewer only, with no download and no print. The skill never retrieves a
PDF and never works around the viewer. The evidence of a standard is its catalogue record,
saved as `docs/refs/<key>.json`.

## Files

| File | Written by | Content |
|---|---|---|
| `docs/refs/<key>.json` | `std_catalog.py` | catalogue record: identification, edition history, `preface_scope`, `related`, `url`, `retrieved`, `attempt` |
| `normes.json` | the model | verdicts: `{"language": "fr", "standards": [{"key", "verdict": "required" or "not_required", "justification"}]}` |
| `normes.bib` | `std_refs.py bib` | one `@techreport` per standard of the verdicts, `url` to the catalogue page (a standard has no DOI) |
| `generated/normes.tex` | `std_refs.py render` | up to four `longtable`s (standards and laws, each required and not required), each row `\textbf{designation}~\cite{key}`, title, justification |

Keys are `<body><year><base>`: `csa2023z432`, `csa2023c222no2504`, `iec201360529`,
`ieeestd20181584`, `ised2020ices003`. Cite the edition in the
report's language (`CSA Z432:F23` in a French report).

The report loads `\usepackage{longtable,array}`, `\usepackage[table]{xcolor}`, adds
`normes` to its bibliography, and includes the table with `\input{generated/normes}`.

## Commands

Interpreter: the ResearchTools `.venv-skills`. From another project the scripts are under
`~/.claude/skills/engineering-standards/scripts/`. Every command prints a JSON report;
exit 0 done, 1 failure or findings, 2 refusal.

```bash
S=~/.claude/skills/engineering-standards/scripts
python $S/std_catalog.py search "protection des machines"
python $S/std_catalog.py fetch "CSA Z432" --out-dir docs/refs --lang fr [--dry-run]
python $S/std_catalog.py related docs/refs/csa2023z432.json --out-dir docs/refs [--depth 1 --max 12]
python $S/std_catalog.py ingest <saved_page.html> --url <page URL> --out-dir docs/refs
python $S/std_catalog.py --provider iec fetch IP65 --out-dir docs/refs
python $S/std_catalog.py --provider ieee fetch https://standards.ieee.org/ieee/1584/5802/ --out-dir docs/refs
python $S/std_catalog.py --provider ised fetch ICES-003 --out-dir docs/refs
python $S/std_catalog.py --provider legisquebec fetch "RLRQ, c. P-39.1" --out-dir docs/refs --amending "Loi 25" --articles "1,3.3,8.1"
python $S/std_catalog.py --provider legisquebec pdf <official PDF URL> --designation "Loi 25" --out-dir docs/refs
python $S/std_refs.py validate --refs docs/refs --verdicts normes.json
python $S/std_refs.py bib      --refs docs/refs --verdicts normes.json --out normes.bib
python $S/std_refs.py render   --refs docs/refs --verdicts normes.json --out generated/normes.tex [--previous normes.prev.json]
python $S/std_refs.py check    report.tex --refs docs/refs [--verdicts normes.json] [--strict]
```

## Entry point 1 - standards for a project

1. Read the project (the submission's requirements, its equipment, its scope). List the
   subjects a standard could govern: machinery safeguarding, electrical equipment, risk
   assessment, robots, enclosures, EMC, and so on.
2. `search` each subject and each designation already known (CSA, and ISED's ICES list).
   Keep the standard cards only (training courses share the base and are not standards).
   IEC and IEEE pages are found by a web search, then fetched by URL; an IP code is
   fetched as is (`fetch IP65`).
3. `fetch` each candidate, then `related` on the strongest ones (default depth 1, at most 12
   pages per run). Every record lands in `docs/refs/`.
4. Read each record's `preface_scope` and write `normes.json`. Every examined standard gets a
   verdict:
   - `required`: name the element of the scope that the project falls under (the equipment,
     the activity, the phase), in one or two sentences;
   - `not_required`: name the exclusion or the missing element (outside the scope, a
     withdrawn edition, a product the project does not use).
   A justification shorter than `justification_min_chars` is refused. A `required` verdict
   on a withdrawn edition is refused: fetch and cite the current edition.
5. `validate`, then `bib` and `render`. Place the `\cite{}` of each required standard in the
   sentence of the report that states the requirement.

## Entry point 2 - validate a report

1. `check report.tex --refs docs/refs`. It lists every designation written and every standard
   `\cite{}`, with the citing sentence and the record's `preface_scope`, and these findings:
   `not_fetched` (no record yet: `fetch` it), `withdrawn_edition` (the edition written is not
   the current one, the current designation is given), `unknown_key`, and with `--verdicts`,
   `missing_citation` (a required standard never cited) and `cited_not_required`.
2. For each mention, judge the sentence against the Préface / Portée: does the standard say
   what the sentence makes it say? A sentence that stretches a standard beyond its scope is
   rewritten or loses the citation.
3. Then run entry point 1 on the same project: a missing standard is added with its
   justification, a cited standard that does not apply moves to `not_required` with its
   reason. Entry point 2 never stops entry point 1.

## First creation or iteration

- **First creation of the report**: write the citations and the table directly, no marks.
- **Improvement iteration**: keep the previous verdicts (`normes.prev.json`) and render with
  `--previous` (new rows in `\added{}`, removed rows in `\deleted{}`); every change to the
  report's prose goes through the `latex-hygiene` audit-plan path (`tex_patch.py`) with
  `\added{}`, `\deleted{}`, `\replaced{}` of the `changes` package.

## Plain request, browser, attempts and fallback

A provider whose block sets `http_first` (IEC, IEEE, ISED: measured 2026-12-10 to answer a
plain request) is read first by one plain HTTPS request. It names the tool with the generic
`http_user_agent` (no browser imitated, no person, organisation or repository named),
follows a redirect only to an allowed host, and reads at most `http_max_bytes`. A refusal
(HTTP 401, 403, 429 or a block page) sends that page and the rest of the run to the browser;
a page without its marker sends that page only. A provider may set its own `page_delay_s`
(ISED: 10 s, the Crawl-delay of its robots.txt).

Otherwise, and as fallback, `std_catalog.py` uses the browser of `scopus/scripts/browser_fetch.py`: the installed Chrome
through Playwright and the ResearchTools persistent profile (`~/.claude/scopus-browser-profile`,
its cookie history). It escalates through the attempts of `engineering-standards.json` and
never goes back down within a run:

1. `background`: headless, ResearchTools profile;
2. `visible`: visible window, ResearchTools profile;
3. `visible-fresh`: visible window, fresh profile;
4. `visible-fresh-human`: same, plus a window of `human_window_s` for the owner to clear a
   check by hand.

Measured 2026-12-10 on the CSA catalogue: headless Chrome gets the Cloudflare block page
("Attention Required", the user agent says HeadlessChrome), and so did a visible window on
the ResearchTools profile; a visible window on a fresh profile read the page. The script
never alters the user agent and uses no anti-detection: a blocked attempt is reported, not
disguised.

When every attempt fails the command exits 1 with each failure named. The fallback is then
manual and stated: open the page with the session's Playwright MCP browser, save
`document.documentElement.outerHTML` to a file (`browser_evaluate` with `filename`), and run
`std_catalog.py ingest <file> --url <page URL> --out-dir docs/refs`. The record is the same,
with `attempt: "manual"`. The model saves the page; it does not read it.

## Laws (Quebec first): `--provider legisquebec`

Procedure approved by the owner 2026-12-10. Most projects must check **Loi 25** (LQ 2021,
c. 25, bill 64), the act that modernised the protection of personal information.

1. **Identify by a web search** (the session's WebSearch, never the script): the common name
   gives the official citation and the consolidated laws it amends. Loi 25 is an *amending*
   act, unreadable alone ("l'article 3 de cette loi est modifié..."); the law in force is the
   consolidated text, for a business mostly RLRQ, c. P-39.1 (private sector), for a public body
   RLRQ, c. A-2.1. The Civil Code (RLRQ, c. CCQ-1991, arts. 35 to 41 on privacy) is the
   ground of P-39.1 (its art. 1).
2. **Download the official annual act PDF** found by the search (Publications du Québec; a
   government text, downloadable, unlike a CSA standard):
   `std_catalog.py --provider legisquebec pdf <PDF URL> --designation "Loi 25" --out-dir docs/refs`
   writes `lq2021c25.pdf` and `lq2021c25.json` (title, assent date, NOTES EXPLICATIVES as the
   scope, the consolidated laws it amends as related). Only an https URL on `pdf_hosts` is
   downloaded, and every redirect hop must stay on `pdf_hosts` too (`download_pdf`, with
   form-service's size cap and the `%PDF` magic-byte check).
3. **Read the consolidated law on LégisQuébec** (plain HTTP gets a 403, a browser reads it):
   `std_catalog.py --provider legisquebec fetch "RLRQ, c. P-39.1" --out-dir docs/refs --amending "Loi 25" --articles "1,3.3,8.1"`,
   or the manual fallback (save the page with the session browser, then
   `ingest <file> --url <page URL> --articles ... --amending ...`). The record keeps the
   "À jour au" date, article 1 as the scope, every amending act with the articles it touched,
   and **the text of the articles that concern the project** (`--articles` by number or range,
   `--amending` for every article an act introduced or changed, each with its history note).
4. **Verdict per law**, justified by article (for a connected system that identifies
   employees: art. 3.3, privacy impact assessment; art. 8.1, technology that identifies,
   locates or profiles, work performance named). No personal information collected: not
   required, with that reason.

Citation format approved by the owner: `@misc` with `howpublished = {RLRQ, c. P-39.1}` or
`{LQ 2021, c. 25}`, the consolidation or assent date in the note, the official URL. Keys:
`rlrqp391`, `ccq1991`, `lq2021c25`. Laws get their own tables ("Lois et règlements
applicables au projet", `tab:lois-applicables-projet`; and the not-applicable one).
Measured 2026-12-10: LQ 2021, c. 25 touched 110 articles of P-39.1, among them 3.3
(`2021, c. 25, a. 103`) and 8.1 (`2021, c. 25, a. 107`); P-39.1 was "À jour au 15 octobre 2026".

## Other standards bodies: IEC (and IP codes), IEEE, ISED ICES

Measured 2026-12-10, all three by plain HTTPS requests.

- **IEC (CEI in French)**, `--provider iec`, `webstore.iec.ch/en/publication/<id>`: reference,
  title, the abstract (used as scope), publication date, edition, stability date, pages, the
  edition history with status (PUBLISHED, REVISED, REPLACED, WITHDRAWN), the edition under
  development (IEC 60529 edition 3.0 forecast 2027-12-31) and related publications. The IEC
  search shows no result without a browser: a page is fetched by its URL, found by a web
  search, or through `known_pages`.
- **IP codes** (IP65, IPX4, IP6X, IP54H): defined by IEC 60529, whose known page is the
  target of every code. `fetch IP65` writes the IEC 60529 record with `ip_codes`, the meaning
  of each digit (summary of the IEC 60529 tables; the standard prevails), accumulated across
  runs. A trailing K (IP69K, IPX9K) belongs to ISO 20653 (road vehicles), not IEC 60529,
  which has IPX9 instead: `fetch IP69K` is refused with that reason, and `check` reports it.
- **IEEE**, `--provider ieee`, the official IEEE SA page `standards.ieee.org/ieee/<number>/<id>/`:
  designation, title, status (`Active Standard`; `Superseded`, `Inactive` are withdrawn),
  scope, dates, the edition it supersedes. The `<id>` cannot be guessed (a guessed URL
  opened another standard): find the page by a web search. A project page (`IEEE P1584`,
  `Active PAR`) is refused, since a draft cannot be cited. The owner asked that an IEEE
  standard be cited from the standards store `store.accuristech.com`, not IEEE Xplore: the
  store link of the IEEE SA page becomes the BibTeX `url` (`cite_url`), with no DOI. The store
  itself is never read: its robots.txt disallows Anthropic's agents by name and a plain
  request meets a Cloudflare challenge.
- **ISED ICES** (NMB in French), `--provider ised`: `search` reads ISED's ICES list
  (ICES-Gen, 001 to 006, 008); a page gives the issue and its date (ICES-003 Issue 7,
  2020-10-15), the preface, the section 1 Scope with its subsections, and the issue it
  replaced. A report that writes an older issue (`NMB-003, édition 6`) gets
  `withdrawn_edition`.

## Adding a standards body (ISO, EU, ...)

A new block under `providers` in `engineering-standards.json` (the common keys: parser, kind
`standard` or `law`, key_prefix, cite_key_pattern, catalogue_base, institution, address,
expected_markers; plus the keys its parser lists in `REQUIRED_KEYS`) and a parser module
`std_<body>.py` with `normalize`, `mentions`, `parse_product`, `parse_search` (and
`product_url` when pages are reached by citation or a known page rather than a search, with
`NO_URL_HINT` saying where to find the page; `filter_cards` when the search page lists every
standard). Optional block keys: `http_first`, `page_delay_s`, `allowed_hosts`, `known_pages`.
Measure the catalogue pages first (R14): no selector is written from memory.

## Limits

- The catalogue page structure can change; a page without its expected marker fails the
  attempt instead of writing an empty record. Fix the adapter from a saved page.
- `check` finds a designation by pattern; a standard named only by its title is not found.
- The English status words and the English catalogue path are not measured.
- IEC and IEEE have no catalogue search here: their pages come from a web search.
- The IEEE 'Superseded by' row of an older page is read by its label, not measured; the
  French ICES page (`url_fr`) is recorded but not parsed.
