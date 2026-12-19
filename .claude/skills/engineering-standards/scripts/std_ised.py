# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-10

"""
std_ised - ISED Canada adapter of the engineering-standards skill: reads the
Interference-Causing Equipment Standards (ICES, NMB in French) published by Innovation,
Science and Economic Development Canada into the provider-neutral record, lists them from
the ICES list page, and recognises ICES and NMB designations in a report.

Pure functions: no browser and no network here. The page structure was read from the live
pages on 2026-12-10: the list page has one card per ICES (span.small with a strong
designation, then p.small with the link); an ICES page has h1#wb-cont, 'Issue 7 / October
15, 2020' in the first paragraph of div.field--name-body, and details sections whose h2 ids
are sP (preface) and s1 (scope), with s1.1, s1.2 ... subsections.

ISED publishes only the issue in force on the page, so a fetched record is current; an
older issue named in the preface ('replaces ICES-003, issue 6') enters the edition history
as withdrawn.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin

from std_common import Node, ParseError, clean, parse_html

PROVIDER = "ised"
HAS_SEARCH = True

# Keys the provider block must carry besides the common ones (checked by std_catalog).
REQUIRED_KEYS = ("search_path", "designation_pattern", "scope_section", "preface_section",
                 "months_en")


def normalize(designation: str, pcfg: dict[str, Any]) -> dict[str, Any] | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read an ICES designation, in English (ICES-003) or French (NMB-003),
        with an optional issue number ('ICES-003 Issue 7', 'NMB-003, édition 7').

    Inputs:
        designation (str): designation as written.
        pcfg (dict): provider block (designation_pattern).

    Outputs:
        dict | None: base ('ICES-003', 'ICES-GEN'), french (written NMB),
            issue (int or None), edition (None), edition_year (None: an ICES
            is identified by its issue, not its year). None when the whole
            text is not an ICES designation.
    --------------------------------------------------------------------------
    """
    text = clean(designation)
    m = re.match(pcfg["designation_pattern"], text)
    if not m or m.end() != len(text):
        return None
    return _from_match(m)


def _from_match(m: re.Match) -> dict[str, Any]:
    """Build the normalized dict of normalize from a match of designation_pattern."""
    prefix, number, issue = m.group(1), m.group(2), m.group(3)
    # NMB-003 is the French name of ICES-003: one base for both languages.
    return {"base": "ICES-%s" % number.upper(), "french": prefix.upper() == "NMB",
            "issue": int(issue) if issue else None, "edition": None, "edition_year": None}


def make_key(prefix: str, year: int | None, base: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the citation key <body><year><designation>, for example
        ised2020ices003 for ICES-003 issue 7 of 2020.

    Inputs:
        prefix (str): key_prefix of the provider ('ised').
        year (int | None): year of the issue; 0000 when unknown.
        base (str): designation base ('ICES-003').

    Outputs:
        str: the key, lower-case letters and digits only.
    --------------------------------------------------------------------------
    """
    return "%s%s%s" % (prefix, year if year else "0000", re.sub(r"[^a-z0-9]", "", base.lower()))


def mentions(text: str, pcfg: dict[str, Any]) -> list[dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find every ICES or NMB designation written in a text.

    Inputs:
        text (str): text to scan.
        pcfg (dict): provider block (designation_pattern).

    Outputs:
        list[dict]: designation as written, start offset, base, issue,
            edition, edition_year (None), french.
    --------------------------------------------------------------------------
    """
    out = []
    for m in re.finditer(pcfg["designation_pattern"], text):
        norm = _from_match(m)
        out.append({"designation": clean(m.group(0)), "start": m.start(), **norm})
    return out


def parse_search(html: str, url: str, pcfg: dict[str, Any]) -> list[dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the ICES list page into one card per standard.

    Inputs:
        html (str): list page source.
        url (str): its URL, to make links absolute.
        pcfg (dict): provider block.

    Outputs:
        list[dict]: designation, title, summary, url, type, is_standard,
            year (None), base, french (False), edition_year (None).
    --------------------------------------------------------------------------
    """
    root = parse_html(html)
    out = []
    for span in root.find_all(tag="span", cls="small"):
        strong = span.find(tag="strong")
        norm = normalize(strong.text(), pcfg) if strong is not None else None
        if norm is None:
            continue
        # The card is the details element around the summary: its paragraph
        # holds the link to the standard and a one-sentence description.
        details = span.parent.parent if span.parent is not None else None
        para = details.find(tag="p") if details is not None else None
        link = para.find(tag="a") if para is not None else None
        if link is None:
            continue
        title = clean(span.text()[len(strong.text()):])
        out.append({"designation": strong.text(), "title": title,
                    "summary": para.text(), "url": urljoin(url, link.attrs.get("href", "")),
                    "type": "ICES", "is_standard": True, "year": None, "base": norm["base"],
                    "french": False, "edition_year": None})
    return out


def filter_cards(cards: list[dict[str, Any]], query: str,
                 pcfg: dict[str, Any]) -> list[dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Keep the cards that answer a query: the card of a designation
        ('ICES-003', 'NMB-003'), or the cards whose title or description
        holds the query words, most words first.

    Inputs:
        cards (list[dict]): every card of the list page.
        query (str): designation or keywords.
        pcfg (dict): provider block.

    Outputs:
        list[dict]: the matching cards.
    --------------------------------------------------------------------------
    """
    norm = normalize(query, pcfg)
    if norm is not None:
        return [c for c in cards if c["base"] == norm["base"]]
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2]
    scored = []
    for card in cards:
        hay = (card["title"] + " " + card["summary"]).lower()
        score = sum(1 for w in words if w in hay)
        if score:
            scored.append((score, card))
    scored.sort(key=lambda sc: -sc[0])
    return [card for _, card in scored]


def _section_id(details: Node) -> str:
    """The id of the heading in a details element's summary, '' when none."""
    summary = details.find(tag="summary")
    for tag in ("h2", "h3", "h4"):
        h = summary.find(tag=tag) if summary is not None else None
        if h is not None and h.attrs.get("id"):
            return h.attrs["id"]
    return ""


def _iso_date(text: str, pcfg: dict[str, Any]) -> str | None:
    """'October 15, 2020' -> '2020-10-15', with the configured month names."""
    m = re.search(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})", text)
    if not m:
        return None
    month = pcfg["months_en"].get(m.group(1).lower())
    if not month:
        return None
    return "%s-%02d-%02d" % (m.group(3), month, int(m.group(2)))


def parse_product(html: str, url: str, pcfg: dict[str, Any],
                  options: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read one ICES page into the provider-neutral record: designation,
        issue and date, title, preface, the scope section (1. Scope and its
        subsections), the replaced issue, and the other ICES it names.

    Inputs:
        html (str): page source.
        url (str): the page URL (the canonical link wins when present).
        pcfg (dict): provider block.
        options (dict | None): unused, accepted so every adapter has one
            signature.

    Outputs:
        dict: the record, with the ICES fields issue, date, preface,
            designation_fr and url_fr.

    Raises:
        ParseError: no heading, a heading without an ICES designation, no
            issue line, or no scope section.
    --------------------------------------------------------------------------
    """
    root = parse_html(html)
    h1 = root.find(tag="h1", id_="wb-cont") or root.find(tag="h1")
    if h1 is None or not h1.text():
        raise ParseError("no heading (h1#wb-cont)")
    heading = h1.text()
    m = re.search(pcfg["designation_pattern"], heading)
    if not m:
        raise ParseError("heading %r names no ICES" % heading)
    norm = _from_match(m)
    # The title follows the designation after a dash (an em dash on the page).
    title = clean(re.sub(r"^[\s\-–—:]+", "", heading[m.end():])) or heading

    body = root.find(cls="field--name-body")
    if body is None:
        raise ParseError("no page body (div.field--name-body)")
    issue = date = None
    for p in body.find_all(tag="p"):
        im = re.search(r"Issue\s+(\d+)", p.text())
        if im:
            issue, date = int(im.group(1)), _iso_date(p.text(), pcfg)
            break
    if issue is None:
        raise ParseError("no issue line ('Issue N') in %s" % norm["base"])

    preface_parts, scope_parts = [], []
    scope_id = pcfg["scope_section"]
    for details in body.find_all(tag="details"):
        sid = _section_id(details)
        if sid == pcfg["preface_section"]:
            preface_parts.append(details.text())
        elif sid == scope_id or sid.startswith(scope_id + "."):
            scope_parts.append(details.text())
    if not scope_parts:
        raise ParseError("no scope section (id %s) in %s" % (scope_id, norm["base"]))
    preface = "\n\n".join(preface_parts)
    scope = "\n\n".join(scope_parts)

    canonical = root.find(tag="link", pred=lambda n: n.attrs.get("rel") == "canonical")
    page_url = (canonical.attrs.get("href") if canonical is not None else "") or url
    french = root.find(tag="link", pred=lambda n: n.attrs.get("hreflang") == "fr")
    year = int(date[:4]) if date else None
    designation = "%s Issue %d" % (norm["base"], issue)

    history = [{"year": year, "status_word": "Issue %d" % issue, "status": "current",
                "designation": designation, "url": page_url}]
    rep = re.search(r"replaces\s+(ICES-\w+),?\s*issue\s*(\d+)", preface, re.I)
    if rep:
        history.append({"year": None, "status_word": "replaced", "status": "withdrawn",
                        "designation": "%s Issue %s" % (rep.group(1).upper(), rep.group(2)),
                        "url": ""})
    # Other ICES named in the preface or the scope (ICES-003 sends separately
    # marketed power supplies to ICES-001): listed, not followed, since their
    # pages are reached through the list page.
    related, seen = [], {norm["base"]}
    for rm in re.finditer(pcfg["designation_pattern"], preface + "\n" + scope):
        base = _from_match(rm)["base"]
        if base not in seen:
            seen.add(base)
            related.append({"designation": base, "title": "", "status_word": "",
                            "status": "unknown", "url": ""})

    return {"schema": "engineering-standard/1", "provider": PROVIDER, "kind": "standard",
            "key": make_key(pcfg["key_prefix"], year, norm["base"]),
            "designation": designation, "base": norm["base"], "french": False,
            "edition": str(issue), "issue": issue, "title": title, "languages": None,
            "year": year, "publisher": "ISED", "pages": [], "status": "current",
            "status_word": "Issue %d" % issue, "edition_history": history,
            "preface_scope": scope, "preface": preface, "related": related,
            "url": page_url, "date": date,
            "designation_fr": norm["base"].replace("ICES-", "NMB-", 1),
            "url_fr": french.attrs.get("href") if french is not None else None}
