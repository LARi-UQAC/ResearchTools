# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-10

"""
std_legisquebec - Quebec legislation adapter of the engineering-standards skill.

Two kinds of text:
  * a consolidated law (RLRQ, the Code civil du Québec included) read on LégisQuébec, the
    text in force: its object article stands in for a standard's Préface / Portée, and its
    historical notes tell which articles an amending act (for example LQ 2021, c. 25, the
    "Loi 25") introduced or changed;
  * an annual act (LQ year, c. n) published as a PDF by the Publications du Québec: its
    "NOTES EXPLICATIVES" are the scope, and "LOIS MODIFIÉES PAR CETTE LOI" lists the
    consolidated laws it amends.

Pure functions: no browser, no network, no PDF reader here. Page structure read from live
LégisQuébec pages on 2026-12-10 (div.Identification-Id, div.section#se:N,
div.HistoricalNote, span.Hidden duplicates, div.text-end "À jour au").
"""

from __future__ import annotations

import re
from typing import Any

from std_common import Node, ParseError, clean, parse_html

PROVIDER = "legisquebec"
HAS_SEARCH = False  # laws are identified by a web search in the session, not here

# Keys the provider block must carry besides the common ones (checked by std_catalog).
REQUIRED_KEYS = ("document_path", "pdf_hosts", "hidden_class", "aliases", "months_fr",
                 "chapter_pattern", "annual_pattern", "ccq_pattern", "ccq_chapter",
                 "annual_markers", "annual_pages_read")

_ANNUAL_BASE = "LQ {year}, c. {num}"


def _resolve_alias(text: str, pcfg: dict[str, Any]) -> str:
    """Replace a common name ('Loi 25', 'Code civil du Québec') by its official designation."""
    return pcfg["aliases"].get(clean(text).lower(), text)


def normalize(designation: str, pcfg: dict[str, Any]) -> dict[str, Any] | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Turn a law citation into its base: 'P-39.1' for a consolidated law,
        'CCQ-1991' for the Civil Code, 'LQ 2021, c. 25' for an annual act.

    Details:
        A common name is first replaced through the aliases of the config, so
        'Loi 25' gives 'LQ 2021, c. 25'. Laws carry no edition year: the text
        in force is the consolidated one, dated by its 'À jour au'.

    Inputs:
        designation (str): citation as written ('RLRQ, c. P-39.1',
            'chapitre P-39.1', 'C.c.Q.', 'LQ 2021, c. 25', 'Loi 25').
        pcfg (dict): provider block.

    Outputs:
        dict | None: base, kind ('consolidated' or 'annual'), edition_year
            (always None), french (True). None when not a law citation.
    --------------------------------------------------------------------------
    """
    text = clean(_resolve_alias(designation, pcfg))
    if re.search(pcfg["ccq_pattern"], text, flags=re.IGNORECASE):
        return {"base": pcfg["ccq_chapter"], "kind": "consolidated", "edition_year": None,
                "french": True}
    m = re.search(pcfg["annual_pattern"], text, flags=re.IGNORECASE)
    if m:
        return {"base": _ANNUAL_BASE.format(year=m.group(1), num=m.group(2)), "kind": "annual",
                "edition_year": None, "french": True}
    m = re.search(pcfg["chapter_pattern"], text, flags=re.IGNORECASE)
    if m:
        return {"base": m.group(1).upper(), "kind": "consolidated", "edition_year": None,
                "french": True}
    return None


def make_key(base: str, pcfg: dict[str, Any]) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the citation key of a law: rlrqp391 for RLRQ c. P-39.1, ccq1991
        for the Civil Code, lq2021c25 for an annual act.

    Inputs:
        base (str): base from normalize.
        pcfg (dict): provider block (key_prefix, ccq_chapter).

    Outputs:
        str: lower-case letters and digits only.
    --------------------------------------------------------------------------
    """
    flat = re.sub(r"[^a-z0-9]", "", base.lower())
    if base == pcfg["ccq_chapter"] or base.startswith("LQ "):
        return flat
    return pcfg["key_prefix"] + flat


def designation_for(base: str, pcfg: dict[str, Any]) -> str:
    """The citation written in the table: 'RLRQ, c. P-39.1', 'RLRQ, c. CCQ-1991', 'LQ 2021, c. 25'."""
    return base if base.startswith("LQ ") else "RLRQ, c. %s" % base


def product_url(wanted: dict[str, Any], pcfg: dict[str, Any]) -> str | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        The LégisQuébec URL of a consolidated law. An annual act has no
        consolidated page: None, and the caller uses the pdf command.

    Inputs:
        wanted (dict): normalized citation.
        pcfg (dict): provider block (catalogue_base, document_path).

    Outputs:
        str | None: the page URL.
    --------------------------------------------------------------------------
    """
    if wanted["kind"] != "consolidated":
        return None
    chapter = wanted["base"].lower() if wanted["base"] == pcfg["ccq_chapter"] else wanted["base"]
    return pcfg["catalogue_base"] + pcfg["document_path"].format(chapter=chapter)


def mentions(text: str, pcfg: dict[str, Any]) -> list[dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find every law cited in a text: consolidated chapters, the Civil Code,
        annual acts and the common names listed in the aliases.

    Inputs:
        text (str): text to scan (a report line).
        pcfg (dict): provider block.

    Outputs:
        list[dict]: designation as written, start offset, base, edition_year
            (None), french (True). Overlapping matches keep the first one.
    --------------------------------------------------------------------------
    """
    found: list[tuple[int, int, str]] = []
    alias_re = "|".join(re.escape(a) for a in sorted(pcfg["aliases"], key=len, reverse=True))
    for pattern in (pcfg["annual_pattern"], pcfg["ccq_pattern"], pcfg["chapter_pattern"],
                    r"(?<![\w-])(?:%s)(?![\w-])" % alias_re):
        for m in re.finditer(pattern, text, flags=re.IGNORECASE):
            if any(m.start() < e and s < m.end() for s, e, _ in found):
                continue  # 'LQ 2021, c. 25' must not also count as chapter '25'
            found.append((m.start(), m.end(), m.group(0)))
    out = []
    for start, _end, written in sorted(found):
        norm = normalize(written, pcfg)
        if norm:
            out.append({"designation": clean(written), "start": start, "base": norm["base"],
                        "edition": None, "edition_year": None, "french": True})
    return out


def _text(node: Node, pcfg: dict[str, Any], skip_history: bool = True) -> str:
    """Text of a node without the hidden duplicates and, by default, without the history note."""
    skip = {pcfg["hidden_class"]}
    if skip_history:
        skip.add("HistoricalNote")
    return node.text(skip_classes=skip)


def _iso_date(text: str, pcfg: dict[str, Any]) -> str | None:
    m = re.search(r"(\d{1,2})(?:er)?\s+([a-zéû]+)\s+(\d{4})", text.lower())
    if not m or m.group(2) not in pcfg["months_fr"]:
        return None
    return "%s-%02d-%02d" % (m.group(3), pcfg["months_fr"][m.group(2)], int(m.group(1)))


def _article_number(section_id: str) -> str:
    """se:8_1 -> 8.1 (LégisQuébec writes the decimal point as an underscore in ids)."""
    return section_id.split(":", 1)[1].split("-", 1)[0].replace("_", ".")


def _article_parts(number: str) -> tuple[int, ...]:
    """'2.10' -> (2, 10). Raises ValueError for a part that is not a whole number."""
    return tuple(int(p) for p in number.strip().split("."))


def _in_ranges(number: str, wanted: list[str]) -> bool:
    """True when the article number is listed, or falls in a listed range such as 35-41."""
    for item in wanted:
        if "-" in item:
            lo, hi = item.split("-", 1)
            # Part by part, as integers: a float would read article 2.10 as 2.1.
            try:
                if _article_parts(lo) <= _article_parts(number) <= _article_parts(hi):
                    return True
            except ValueError:
                continue
        elif item == number:
            return True
    return False


def parse_product(html: str, url: str, pcfg: dict[str, Any],
                  options: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read one consolidated law page of LégisQuébec into the provider-neutral
        record.

    Details:
        preface_scope is the text of article 1 (the object and field of
        application of most laws). related lists the amending acts named in
        the historical notes, each with the articles it touched. articles holds
        the text of the articles asked by number or range, plus every article
        touched by the amending act asked (options['amending']).

    Inputs:
        html (str): page source.
        url (str): page URL.
        pcfg (dict): provider block.
        options (dict | None): 'articles' (list of numbers or ranges such as
            '35-41'), 'amending' (citation of an amending act, 'Loi 25' works).

    Outputs:
        dict: schema, provider, kind 'law', key, designation, base, title,
            year (of the consolidation), consolidated_to (ISO date), status,
            edition_history (empty), preface_scope, related, articles, url.

    Raises:
        ParseError: no chapter identification, or a chapter that is not a law
            citation.
    --------------------------------------------------------------------------
    """
    options = options or {}
    root = parse_html(html)
    ident = root.find(cls="Identification-Id")
    if ident is None:
        raise ParseError("no chapter identification (div.Identification-Id)")
    chapter_text = re.sub(r"(?i)^chapitre\s*", "", _text(ident, pcfg))
    norm = normalize("chapitre " + chapter_text, pcfg)
    if norm is None:
        raise ParseError("chapter %r is not a law citation" % chapter_text)

    # The title is the page title after 'chapter - '; the heading on the page is
    # styled upper case by CSS only, so the <title> carries the same words.
    title_node = root.find(tag="title")
    title = title_node.text() if title_node is not None else ""
    title = title.split(" - ", 1)[1] if " - " in title else title

    consolidated = None
    for node in root.find_all(cls="text-end"):
        if "jour au" in node.text():
            consolidated = _iso_date(node.text(), pcfg)
            break

    wanted = [a.strip() for a in options.get("articles") or [] if a.strip()]
    amending = options.get("amending")
    amending_base = normalize(amending, pcfg)["base"] if amending and normalize(amending, pcfg) else None

    sections = [s for s in root.find_all(tag="div", cls="section")
                if s.attrs.get("id", "").startswith("se:")]
    preface = ""
    by_act: dict[str, list[str]] = {}
    articles: dict[str, dict[str, str]] = {}
    for sec in sections:
        number = _article_number(sec.attrs["id"])
        body = _text(sec, pcfg)
        hist_node = sec.find(cls="HistoricalNote")
        history = _text(hist_node, pcfg, skip_history=False) if hist_node is not None else ""
        if number == "1" and not preface:
            preface = body
        acts = []
        for year, num in re.findall(r"(\d{4}), c\. (\d+)", history):
            act = _ANNUAL_BASE.format(year=year, num=num)
            acts.append(act)
            by_act.setdefault(act, [])
            if number not in by_act[act]:
                by_act[act].append(number)
        if _in_ranges(number, wanted) or (amending_base and amending_base in acts):
            articles[number] = {"text": body, "history": history}

    related = sorted(({"designation": act, "articles": arts, "count": len(arts),
                       "status": "current", "url": None} for act, arts in by_act.items()),
                     key=lambda r: (-r["count"], r["designation"]))
    year = int(consolidated[:4]) if consolidated else None
    return {"schema": "engineering-standard/1", "provider": PROVIDER, "kind": "law",
            "law_kind": "consolidated", "key": make_key(norm["base"], pcfg),
            "designation": designation_for(norm["base"], pcfg), "base": norm["base"],
            "french": True, "edition": None, "title": title, "languages": "Français",
            "year": year, "publisher": "Éditeur officiel du Québec", "pages": [],
            "status": "current", "consolidated_to": consolidated, "edition_history": [],
            "preface_scope": preface, "related": related, "articles": articles,
            "amending_asked": amending_base, "url": url}


def parse_annual_text(text: str, url: str, pcfg: dict[str, Any], designation: str
                      ) -> dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the text of an annual act PDF (first pages) into a record: title,
        assent date, explanatory notes as the scope, and the consolidated laws
        it amends as related products.

    Inputs:
        text (str): text of the first pages of the PDF.
        url (str): the PDF URL.
        pcfg (dict): provider block (annual_markers, months_fr).
        designation (str): citation of the act ('LQ 2021, c. 25' or 'Loi 25').

    Outputs:
        dict: the record, kind 'law', law_kind 'annual'.

    Raises:
        ParseError: the citation is not an annual act, or the text has no
            explanatory notes (not the expected PDF).
    --------------------------------------------------------------------------
    """
    norm = normalize(designation, pcfg)
    if norm is None or norm["kind"] != "annual":
        raise ParseError("%r is not an annual act citation (LQ year, c. n)" % designation)
    marks = pcfg["annual_markers"]
    flat = re.sub(r"[ \t]+\n", "\n", text)
    i = flat.find(marks["notes"])
    if i < 0:
        raise ParseError("no %r in the text: not the expected act" % marks["notes"])
    j = flat.find(marks["amended"], i)
    k = flat.find(marks["enacting"], j if j >= 0 else i)
    notes = clean(flat[i + len(marks["notes"]): j if j >= 0 else k if k >= 0 else None])
    related = []
    if j >= 0:
        block = flat[j: k if k >= 0 else None]
        for m in re.finditer(r"−?\s*(Loi[^;]*?|Code[^;]*?)\s*\(\s*chapitre\s+([A-Z]{1,3}-[\d.]+)\s*\)",
                             block, flags=re.S):
            chapter = m.group(2).rstrip(".")
            related.append({"designation": "RLRQ, c. %s" % chapter, "title": clean(m.group(1)),
                            "status": "current",
                            "url": product_url({"kind": "consolidated", "base": chapter}, pcfg)})
    head = flat[:i]
    tm = re.search(r"\(\s*\d{4},\s*chapitre\s+\d+\s*\)\s*(.+?)\s*Présenté", head, flags=re.S)
    title = clean(tm.group(1)) if tm else ""
    am = re.search(r"Sanctionné le ([^\n]+)", head)
    assented = _iso_date(am.group(1), pcfg) if am else None
    year = int(re.search(r"\d{4}", norm["base"]).group(0))
    return {"schema": "engineering-standard/1", "provider": PROVIDER, "kind": "law",
            "law_kind": "annual", "key": make_key(norm["base"], pcfg),
            "designation": norm["base"], "base": norm["base"], "french": True, "edition": None,
            "title": title, "languages": "Français", "year": year,
            "publisher": "Éditeur officiel du Québec", "pages": [], "status": "current",
            "assented": assented, "edition_history": [], "preface_scope": notes,
            "related": related, "articles": {}, "url": url}


def parse_search(html: str, url: str, pcfg: dict[str, Any]) -> list[dict[str, Any]]:
    """No catalogue search for laws: they are identified by a web search in the session."""
    raise ParseError("legisquebec has no search: identify the law by a web search, "
                     "then fetch its chapter (RLRQ, c. P-39.1) or its PDF")
