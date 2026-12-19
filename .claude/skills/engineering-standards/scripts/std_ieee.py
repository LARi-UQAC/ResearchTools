# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-10

"""
std_ieee - IEEE adapter of the engineering-standards skill: reads the official IEEE SA page
of a standard (standards.ieee.org/ieee/<number>/<id>/) into the provider-neutral record, and
recognises IEEE designations in a report.

Pure functions: no browser and no network here. The page structure was read from a live
IEEE SA page on 2026-12-10 (h1#stnd-designation, h2#stnd-title, dd#stnd-status,
div#stnd-description, dd#stnd-published-date, dd#stnd-superseding, a#stnd-buy-url).

Citation source: the owner asked that an IEEE standard be cited from the standards store
(store.accuristech.com), not from IEEE Xplore. The IEEE SA page carries the store link, which
becomes the citation URL; the store itself is never read here, because its robots.txt
disallows Anthropic's agents by name and a plain request meets a Cloudflare challenge
(measured 2026-12-10). No DOI is recorded, since an IEEE DOI resolves to Xplore.

The IEEE SA search shows no result without a browser and the <id> of a page cannot be
guessed (a guessed URL redirected to another standard), so this adapter has no search: the
page is found by a web search and fetched by URL.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin, urlparse

from std_common import Node, ParseError, clean, parse_html, status_from_words

PROVIDER = "ieee"
HAS_SEARCH = False

# Keys the provider block must carry besides the common ones (checked by std_catalog).
REQUIRED_KEYS = ("known_pages", "status_words", "designation_pattern", "store_link_id",
                 "store_host")

NO_URL_HINT = ("find its IEEE SA page (https://standards.ieee.org/ieee/<number>/<id>/) by a "
               "web search, then fetch it by URL; the <id> cannot be guessed")

# Years a bare number is not taken as a standard for, unless written 'Std' or with an
# edition: 'Proc. IEEE 2019 Int. Conf.' is a conference year, IEEE 2030-2011 a standard.
_YEAR_LIKE = re.compile(r"^(?:19|20)\d\d$")


def normalize(designation: str, pcfg: dict[str, Any]) -> dict[str, Any] | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Split an IEEE designation into its base and edition year, so 'IEEE
        1584-2018', 'IEEE Std 1584-2018' and 'IEEE 1584' share base 'IEEE 1584'.

    Inputs:
        designation (str): designation as written by the page or a report.
        pcfg (dict): provider block (designation_pattern).

    Outputs:
        dict | None: base, french (False), edition (the year digits or None),
            edition_year (int or None). None when the whole text is not an
            IEEE designation.
    --------------------------------------------------------------------------
    """
    text = clean(designation)
    m = re.match(pcfg["designation_pattern"], text)
    if not m or m.end() != len(text):
        return None
    year = m.group(2)
    out = {"base": "IEEE %s" % m.group(1).upper(), "french": False, "edition": year,
           "edition_year": int(year) if year else None}
    if _is_project(m.group(1)):
        out["hint"] = _PROJECT_NOTE
    return out


# Measured 2026-12-10: the IEEE SA pages of P1584 and P1701 are projects (status 'Active
# PAR'), standards still being written. IEEE standard numbers take letter prefixes such
# as C or N (C37.2, N42.14), never P, so a leading P followed by a digit marks a project.
_PROJECT_NOTE = ("an IEEE project (PAR) in development, not a published standard: cite the "
                 "published edition")


def _is_project(number: str) -> bool:
    """True for a project number such as P1584 (P then a digit)."""
    return bool(re.match(r"^P\d", number.upper()))


def make_key(prefix: str, year: int | None, base: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the citation key <body><year><number>, for example
        ieeestd20181584 for IEEE 1584-2018.

    Details:
        The prefix is 'ieeestd' and not 'ieee': ieee, a year and a four-digit
        number has the shape of a Quebec student permanent code,
        which the privacy guard refuses in every commit, so a report citing an
        IEEE standard could never be committed.

    Inputs:
        prefix (str): key_prefix of the provider ('ieeestd').
        year (int | None): publication year; 0000 when unknown.
        base (str): designation base ('IEEE 1584', 'IEEE C37.2').

    Outputs:
        str: the key, lower-case letters and digits only.
    --------------------------------------------------------------------------
    """
    body = re.sub(r"[^a-z0-9]", "", re.sub(r"^ieee", "", base.lower()))
    return "%s%s%s" % (prefix, year if year else "0000", body)


def product_url(wanted: dict[str, Any], pcfg: dict[str, Any]) -> str | None:
    """The IEEE SA page the configuration knows for a base, None otherwise (and for a project)."""
    if wanted.get("hint"):
        return None
    return pcfg["known_pages"].get(wanted["base"])


def mentions(text: str, pcfg: dict[str, Any]) -> list[dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find every IEEE standard designation written in a text.

    Details:
        A bare number that looks like a year (IEEE 2019) is kept only when the
        text says 'Std' or gives an edition, so a conference name is not read
        as a standard.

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
        number, year = m.group(1), m.group(2)
        if _YEAR_LIKE.match(number) and not year and "Std" not in m.group(0):
            continue
        # Ordinary text that starts like a designation: '12th Conference' (an ordinal)
        # and '14-bus', '123-node' (a hyphenated word where an edition year would be).
        if re.fullmatch(r"\d+(?:st|nd|rd|th)", number):
            continue
        if not year and re.match(r"-[A-Za-z]", text[m.end():]):
            continue
        entry = {"designation": clean(m.group(0)), "start": m.start(),
                 "base": "IEEE %s" % number.upper(), "edition": year,
                 "edition_year": int(year) if year else None, "french": False}
        if _is_project(number):
            entry["note"] = _PROJECT_NOTE  # a report citing a draft is told so
        out.append(entry)
    return out


def _definitions(root: Node) -> dict[str, Node]:
    """Label (dt text, lower case) -> its dd element, for every definition list."""
    out: dict[str, Node] = {}
    for dl in root.find_all(tag="dl"):
        label = None
        for child in dl.children:
            if not isinstance(child, Node):
                continue
            if child.tag == "dt":
                label = child.text().lower().rstrip(":")
            elif child.tag == "dd" and label:
                out.setdefault(label, child)
                label = None
    return out


def _year(text: str | None) -> int | None:
    m = re.search(r"(?:19|20)\d\d", text or "")
    return int(m.group(0)) if m else None


def parse_product(html: str, url: str, pcfg: dict[str, Any],
                  options: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read one IEEE SA standard page into the provider-neutral record:
        designation, title, status, scope, dates, the editions it supersedes
        or is superseded by, and the store link used as citation URL.

    Details:
        The 'Superseding' row (measured) links the older edition this one
        replaces; a 'Superseded by' row, when an older page carries one
        (structure not measured), links the newer edition. Both become
        related entries and edition history lines.

    Inputs:
        html (str): page source.
        url (str): the page URL.
        pcfg (dict): provider block.
        options (dict | None): unused, accepted so every adapter has one
            signature.

    Outputs:
        dict: the record, with the IEEE fields published, approved,
            store_url (the citation URL, None when the page has no store
            link on the configured host) and cite_url.

    Raises:
        ParseError: no designation, no title, or a designation that is not
            an IEEE one.
    --------------------------------------------------------------------------
    """
    root = parse_html(html)
    h1 = root.find(id_="stnd-designation")
    if h1 is None or not h1.text():
        raise ParseError("no designation (#stnd-designation)")
    designation = h1.text()
    # A project page is headed 'IEEE P1584' or only 'P1701' (both measured): never
    # a record, since a contract cannot cite a standard still being written.
    if _is_project(re.sub(r"^IEEE\s+", "", designation)):
        raise ParseError("%s is %s" % (designation, _PROJECT_NOTE))
    norm = normalize(designation, pcfg)
    if norm is None:
        raise ParseError("heading %r is not an IEEE designation" % designation)
    title_node = root.find(id_="stnd-title")
    if title_node is None or not title_node.text():
        raise ParseError("no title (#stnd-title) for %r" % designation)
    status_node = root.find(id_="stnd-status") or root.find(cls="stnd-status")
    status_word = status_node.text() if status_node is not None else ""
    status = status_from_words(status_word, pcfg["status_words"])
    desc = root.find(id_="stnd-description")
    scope = desc.text() if desc is not None else ""
    published = root.find(id_="stnd-published-date")
    approved = root.find(id_="stnd-approval-date")
    published_text = published.text() if published is not None else None

    defs = _definitions(root)
    history = [{"year": _year(published_text) or norm["edition_year"],
                "status_word": status_word, "status": status, "designation": designation,
                "url": url}]
    related = []
    for label, older in (("superseding", True), ("superseded by", False)):
        dd = defs.get(label)
        for a in (dd.find_all(tag="a") if dd is not None else []):
            href = urljoin(url, a.attrs.get("href", ""))
            text = a.text()
            # The link text gives the number and year only ('26531-2015').
            designation_rel = text if text.upper().startswith("IEEE") else "IEEE %s" % text
            rel_status = "withdrawn" if older else "unknown"
            related.append({"designation": designation_rel, "title": "",
                            "status_word": label, "status": rel_status, "url": href})
            history.append({"year": _year(text), "status_word": label, "status": rel_status,
                            "designation": designation_rel, "url": href})

    # The store link is read from the page, never followed: the store's robots.txt
    # disallows this kind of agent. Only a link on the configured store host counts.
    store_url = None
    buy = root.find(id_=pcfg["store_link_id"])
    if buy is not None and urlparse(buy.attrs.get("href", "")).netloc == pcfg["store_host"]:
        store_url = buy.attrs["href"]

    year = _year(published_text) or norm["edition_year"]
    return {"schema": "engineering-standard/1", "provider": PROVIDER, "kind": "standard",
            "key": make_key(pcfg["key_prefix"], year, norm["base"]),
            "designation": designation, "base": norm["base"], "french": False,
            "edition": norm["edition"], "title": title_node.text(), "languages": None,
            "year": year, "publisher": "IEEE", "pages": [], "status": status,
            "status_word": status_word, "edition_history": history,
            "preface_scope": scope, "related": related, "url": url,
            "published": published_text,
            "approved": approved.text() if approved is not None else None,
            "store_url": store_url, "cite_url": store_url or url}


def parse_search(html: str, url: str, pcfg: dict[str, Any]) -> list[dict[str, Any]]:
    """The IEEE SA search holds no result without a browser: no search here."""
    raise ParseError("the IEEE adapter has no search: " + NO_URL_HINT)
