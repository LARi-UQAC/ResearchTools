# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-10

"""
std_csa - CSA Group adapter of the engineering-standards skill: reads the public catalogue
pages (store.csastandards.org) into the provider-neutral record, and recognises CSA
designations in a report.

Pure functions: no browser and no network here. The page structure it relies on was read
from live pages on 2026-12-10 (h1.heading-primary, ul.verison-progress, div#prefac,
div#collapseRelated, div.filter-product-card).
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin, urlparse

from std_common import Node, ParseError, clean, edition_year, parse_html

PROVIDER = "csa"
HAS_SEARCH = True

# Keys the provider block must carry besides the common ones (checked by std_catalog).
REQUIRED_KEYS = ("search_path", "standard_card_types", "status_words", "designation_pattern",
                 "bare_designation_pattern")


def status_class(word: str, pcfg: dict[str, Any]) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Map a catalogue status word to 'current', 'withdrawn' or 'unknown'.

    Inputs:
        word (str): the status text shown by the catalogue.
        pcfg (dict): the provider block (status_words).

    Outputs:
        str: one of current, withdrawn, unknown.
    --------------------------------------------------------------------------
    """
    low = clean(word).lower()
    for cls in ("withdrawn", "current"):
        if any(w in low for w in pcfg["status_words"][cls]):
            return cls
    return "unknown"


def normalize(designation: str, pcfg: dict[str, Any]) -> dict[str, Any] | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Split a CSA designation into its base and edition, so two spellings of
        one standard compare equal: 'CSA Z432:F23', 'CSA Z432:23' and
        'Z432-23' all give base 'Z432', edition year 2023.

    Inputs:
        designation (str): designation as written by the catalogue or a report.
        pcfg (dict): provider block (bare_designation_pattern).

    Outputs:
        dict | None: base (upper case, single spaces), french (bool), edition
            (digits or None), edition_year (int or None), reaffirmed (int or
            None). None when the text is not a CSA designation.
    --------------------------------------------------------------------------
    """
    text = clean(designation)
    m = re.match(pcfg["bare_designation_pattern"], text)
    if not m:
        return None
    base = re.sub(r"\s+NO\.?\s*", " NO. ", clean(m.group(1)).upper()).rstrip(".")
    return {"base": base, "french": m.group(2) == "F", "edition": m.group(3),
            "edition_year": edition_year(m.group(3)),
            "reaffirmed": int(m.group(4)) if m.group(4) else None}


def make_key(prefix: str, year: int | None, base: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the citation key <body><year><base>, for example csa2023z432.

    Inputs:
        prefix (str): key_prefix of the provider.
        year (int | None): publication year; 0000 when unknown.
        base (str): designation base.

    Outputs:
        str: the key, lower-case letters and digits only.
    --------------------------------------------------------------------------
    """
    return "%s%s%s" % (prefix, year if year else "0000", re.sub(r"[^a-z0-9]", "", base.lower()))


def mentions(text: str, pcfg: dict[str, Any]) -> list[dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find every CSA designation written in a text (a report line).

    Inputs:
        text (str): text to scan.
        pcfg (dict): provider block (designation_pattern).

    Outputs:
        list[dict]: designation as written, start offset, base, edition,
            edition_year, french.
    --------------------------------------------------------------------------
    """
    out = []
    for m in re.finditer(pcfg["designation_pattern"], text):
        base = re.sub(r"\s+NO\.?\s*", " NO. ", clean(m.group(1)).upper()).rstrip(".")
        out.append({"designation": clean(m.group(0)), "start": m.start(), "base": base,
                    "edition": m.group(3), "edition_year": edition_year(m.group(3)),
                    "french": m.group(2) == "F"})
    return out


def _abs(url: str, href: str) -> str:
    return urljoin(url, href.strip()) if href else ""


def _paragraphs(node: Node) -> str:
    paras = [p.text() for p in node.find_all(tag="p")]
    paras = [p for p in paras if p]
    return "\n\n".join(paras) if paras else node.text()


def parse_product(html: str, url: str, pcfg: dict[str, Any],
                  options: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read one catalogue product page into the provider-neutral record:
        identification, edition history, Préface / Portée and related
        products.

    Inputs:
        html (str): page source after the page scripts ran.
        url (str): the page URL, used to make links absolute.
        pcfg (dict): provider block.
        options (dict | None): unused for a standard (the law adapter takes
            the articles to keep); accepted so every adapter has one signature.

    Outputs:
        dict: schema, provider, kind 'standard', key, designation, base, french, edition,
            title, languages, year, publisher, pages (list of the distinct
            page counts shown), status (current, withdrawn or unknown, read
            from the edition history), edition_history, preface_scope,
            related, url.

    Raises:
        ParseError: no product heading, no title, or no designation that the
            provider pattern recognises.
    --------------------------------------------------------------------------
    """
    root = parse_html(html)
    h1 = root.find(tag="h1", cls="heading-primary")
    if h1 is None or not h1.text():
        raise ParseError("no product heading (h1.heading-primary)")
    designation = h1.text()
    norm = normalize(designation, pcfg)
    if norm is None:
        raise ParseError("heading %r is not a CSA designation" % designation)
    head = h1.parent
    title_node = head.find(cls="heading-secondary") if head else None
    if title_node is None or not title_node.text():
        raise ParseError("no title (.heading-secondary) next to %r" % designation)

    # The three facts under the title (languages, year, publisher) sit in the first
    # list of the heading's container, in no fixed order: each item is recognised
    # by its words, and the item that is neither year nor publisher is the
    # languages line.
    languages = publisher = None
    year = None
    container = head.parent if head is not None and head.parent is not None else root
    ul = container.find(tag="ul")
    for li in (ul.find_all(tag="li") if ul else []):
        t = li.text()
        y = re.search(r"\b(1[89]\d\d|20\d\d)\b", t)
        if y and year is None and re.search(r"(?i)ann[ée]e|year|publication", t):
            year = int(y.group(1))
        elif re.search(r"(?i)publi[ée] par|published by", t):
            publisher = re.sub(r"(?i)^.*?(publi[ée] par|published by)\s*", "", t)
        elif languages is None:
            languages = t
    # The page lists one "Pages: N" per format (PDF, paper) and per language, and
    # the counts differ (measured 2026-12-10: 190 and 204 on CSA Z432), so every
    # distinct count is kept rather than one picked at random.
    pages = sorted({int(n) for n in re.findall(r"Pages\s*:\s*(\d+)", root.text())})

    history = []
    hist_ul = root.find(tag="ul", cls="verison-progress")
    for li in (hist_ul.find_all(tag="li") if hist_ul else []):
        y_node = li.find(cls="year-version")
        s_node = li.find(cls="veriosn-status")
        a = li.find(tag="a")
        if a is None:
            continue
        status_word = s_node.text() if s_node else ""
        y = re.search(r"\d{4}", y_node.text()) if y_node else None
        history.append({"year": int(y.group(0)) if y else None, "status_word": status_word,
                        "status": status_class(status_word, pcfg),
                        "designation": a.text(), "url": _abs(url, a.attrs.get("href", ""))})

    if year is None:
        year = norm["edition_year"]
    # The page heading carries no status: the status of this edition is the one
    # the edition history gives to the same base and the same edition year. The
    # history names the English edition (CSA Z432:23) while the French heading
    # says CSA Z432:F23, so the comparison is on base and year, never on text.
    status = "unknown"
    for h in history:
        hn = normalize(h["designation"], pcfg)
        if hn and hn["base"] == norm["base"] and hn["edition_year"] == norm["edition_year"]:
            status = h["status"]
            break

    # Both accordions are in the HTML before any click (measured 2026-12-10), only
    # hidden with display:none, so no interaction with the page is needed.
    prefac = root.find(id_="prefac")
    preface = _paragraphs(prefac) if prefac is not None else ""

    related = []
    rel = root.find(id_="collapseRelated")
    for item in (rel.find_all(cls="include-product-item") if rel else []):
        a = item.find(tag="a")
        if a is None:
            continue
        p = item.find(tag="p")
        st = item.find(cls="include-item-status")
        word = st.text() if st else ""
        related.append({"designation": a.text(), "title": p.text() if p else "",
                        "status_word": word, "status": status_class(word, pcfg),
                        "url": _abs(url, a.attrs.get("href", ""))})

    return {"schema": "engineering-standard/1", "provider": PROVIDER, "kind": "standard",
            "key": make_key(pcfg["key_prefix"], year, norm["base"]),
            "designation": designation, "base": norm["base"], "french": norm["french"],
            "edition": norm["edition"], "title": title_node.text(), "languages": languages,
            "year": year, "publisher": publisher,
            "pages": pages, "status": status,
            "edition_history": history, "preface_scope": preface, "related": related,
            "url": url}


def parse_search(html: str, url: str, pcfg: dict[str, Any]) -> list[dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read a catalogue search page into a list of result cards.

    Inputs:
        html (str): page source.
        url (str): the search URL, to make links absolute.
        pcfg (dict): provider block (standard_card_types).

    Outputs:
        list[dict]: designation, title, url, type, is_standard, year,
            related_standard, languages, base (None when not a designation).
    --------------------------------------------------------------------------
    """
    root = parse_html(html)
    out = []
    host = urlparse(pcfg["catalogue_base"]).netloc
    for card in root.find_all(cls="filter-product-card"):
        h2 = card.find(tag="h2")
        a = h2.find(tag="a") if h2 else None
        if a is None:
            continue
        href = _abs(url, a.attrs.get("href", ""))
        # A card pointing off the catalogue host is never followed: the browser
        # only reads the configured catalogue.
        if urlparse(href).netloc != host:
            continue
        type_node = card.find(cls="filter-black")
        ctype = type_node.text() if type_node else ""
        title = card.find(cls="filter-product-disc")
        fields = {}
        for tag in card.find_all(cls="filter-publish-tag"):
            t = tag.text()
            if ":" in t:
                k, v = t.split(":", 1)
                fields[clean(k).lower()] = clean(v)
        y = re.search(r"\d{4}", fields.get("publié", fields.get("published", "")))
        # pname holds the designation without the screen-reader text; the link
        # text is the fallback.
        designation = a.attrs.get("pname") or a.text()
        norm = normalize(designation, pcfg)
        out.append({"designation": designation, "title": title.text() if title else "",
                    "url": href, "type": ctype,
                    "is_standard": any(t.lower() == ctype.lower()
                                       for t in pcfg["standard_card_types"]),
                    "year": int(y.group(0)) if y else None,
                    "related_standard": fields.get("norme afférente",
                                                   fields.get("related standard")),
                    "languages": fields.get("langue", fields.get("language")),
                    "base": norm["base"] if norm else None,
                    "french": norm["french"] if norm else None,
                    "edition_year": norm["edition_year"] if norm else None})
    return out
