# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-10

"""
std_iec - IEC (CEI in French) adapter of the engineering-standards skill: reads a public
product page of the IEC webstore (webstore.iec.ch) into the provider-neutral record, reads
the IP codes of IEC 60529 (IP65, IPX4, IP6X ...), and recognises IEC designations and IP
codes in a report.

Pure functions: no browser and no network here. The page structure was read from the live
IEC 60529 page on 2026-12-10 (div.reference-number, div.publication-title,
div#product-description, table.iec-table, and the JSON objects 'lifecycles',
'underDevelopmentProduct' and the related publications written in the page scripts).

The IEC search page shows no result without a browser (measured that day), so this adapter
has no search: a page is fetched by its URL, found by a web search, or through the
known_pages of the configuration (IEC 60529 for every IP code).
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin

from std_common import ParseError, clean, embedded_json, parse_html, status_from_words

PROVIDER = "iec"
HAS_SEARCH = False

# Keys the provider block must carry besides the common ones (checked by std_catalog).
REQUIRED_KEYS = ("known_pages", "status_words", "designation_pattern", "bare_designation_pattern",
                 "ip_pattern", "ip_standard", "ip_foreign", "ip_meanings")

# Message given by std_catalog when a designation has no known page.
NO_URL_HINT = ("find its IEC webstore page (https://webstore.iec.ch/en/publication/<id>) by a "
               "web search, then fetch it by URL")


def ip_code(text: str, pcfg: dict[str, Any]) -> dict[str, Any] | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read an IP code (IP65, IPX4, IP6X, IP54H, IP69K) into its digits, the
        standard that defines it, and the meaning of each digit.

    Details:
        The digits and the letters A to D, H, M, S are defined by IEC 60529.
        A trailing K (IP69K, IPX9K) is defined by ISO 20653 (road vehicles),
        not by IEC 60529, so such a code names ISO 20653 as its standard and
        carries a note; it is never attached to IEC 60529.

    Inputs:
        text (str): the code alone, for example 'IP65'.
        pcfg (dict): provider block (ip_pattern, ip_standard, ip_foreign,
            ip_meanings).

    Outputs:
        dict | None: code, standard, first, second, and their meanings,
            additional and supplementary letters, note (None unless the code
            belongs to another standard). None when the text is not an IP code.
    --------------------------------------------------------------------------
    """
    m = re.fullmatch(pcfg["ip_pattern"], clean(text).replace(" ", ""))
    if not m:
        return None
    return _ip_from_match(m, pcfg)


def _ip_from_match(m: re.Match, pcfg: dict[str, Any]) -> dict[str, Any]:
    """Build the IP dict of ip_code from a match of ip_pattern (groups 1 to 5)."""
    first, second, additional, supplementary, k_letter = m.groups()
    meanings = pcfg["ip_meanings"]
    foreign = pcfg["ip_foreign"].get(k_letter) if k_letter else None
    note = None
    if foreign:
        # Stated rather than silently mapped: an IP69K enclosure is tested to the
        # road-vehicle standard, and IEC 60529 has IPX9 instead.
        note = ("the letter %s is defined by %s, not by %s; %s has IPX9 for high-pressure, "
                "high-temperature water jets" % (k_letter, foreign, pcfg["ip_standard"],
                                                 pcfg["ip_standard"]))
    return {"code": m.group(0), "standard": foreign or pcfg["ip_standard"],
            "first": first, "first_meaning": meanings["first"].get(first),
            "second": second, "second_meaning": meanings["second"].get(second),
            "additional": additional,
            "additional_meaning": meanings["additional"] if additional else None,
            "supplementary": supplementary,
            "supplementary_meaning": meanings["supplementary"].get(supplementary)
            if supplementary else None,
            "note": note}


def normalize(designation: str, pcfg: dict[str, Any]) -> dict[str, Any] | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Split an IEC designation into its base and edition year, so two
        spellings of one standard compare equal: 'IEC 60529', 'CEI 60529' and
        'IEC 60529:1989+AMD1:1999+AMD2:2013 CSV' all give base 'IEC 60529'.
        An IP code gives the base of the standard that defines it.

    Inputs:
        designation (str): designation or IP code, as written.
        pcfg (dict): provider block.

    Outputs:
        dict | None: base, french (written CEI), edition (None), edition_year
            (the last year of the designation, the newest amendment of a
            consolidated version), and for an IP code 'ip' (see ip_code) and,
            for a code of another standard, 'hint' (why it cannot be fetched
            here). None when the text is neither.
    --------------------------------------------------------------------------
    """
    text = clean(designation)
    ip = ip_code(text, pcfg)
    if ip is not None:
        out = {"base": ip["standard"], "french": False, "edition": None, "edition_year": None,
               "ip": ip}
        if ip["note"]:
            out["hint"] = "%s: %s" % (ip["code"], ip["note"])
        return out
    m = re.match(pcfg["bare_designation_pattern"], text)
    if not m:
        return None
    # Keep the document type (IEC/TS, IEC/TR) in the base: a technical
    # specification and an international standard of the same number differ.
    base = "IEC%s %s" % (m.group(1).upper(), m.group(2))
    years = re.findall(r"(?<!\d)((?:19|20)\d\d)(?!\d)", m.group(3))
    return {"base": base, "french": text.upper().startswith("CEI"), "edition": None,
            "edition_year": int(max(years)) if years else None}


def make_key(prefix: str, year: int | None, base: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the citation key <body><year><number>, for example
        iec201360529 for IEC 60529 of 2013.

    Inputs:
        prefix (str): key_prefix of the provider ('iec').
        year (int | None): publication year; 0000 when unknown.
        base (str): designation base ('IEC 60529', 'IEC/TS 62443-1-1').

    Outputs:
        str: the key, lower-case letters and digits only.
    --------------------------------------------------------------------------
    """
    body = re.sub(r"[^a-z0-9]", "", re.sub(r"^iec", "", base.lower()))
    return "%s%s%s" % (prefix, year if year else "0000", body)


def product_url(wanted: dict[str, Any], pcfg: dict[str, Any]) -> str | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Return the page URL the configuration knows for a base (IEC 60529,
        the target of every IP code), None otherwise.

    Inputs:
        wanted (dict): normalized designation (base).
        pcfg (dict): provider block (known_pages).

    Outputs:
        str | None: the page URL, None when it must be found by a web search.
    --------------------------------------------------------------------------
    """
    if wanted.get("hint"):
        return None  # an IP code of another standard: nothing to fetch on IEC
    return pcfg["known_pages"].get(wanted["base"])


def mentions(text: str, pcfg: dict[str, Any]) -> list[dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find every IEC designation and every IP code written in a text.

    Details:
        A designation preceded by a slash is skipped: 'ISO/IEC 27001' is a
        joint ISO standard and 'IEEE/IEC 62582' an IEEE one, so neither is
        reported as an IEC standard here.

    Inputs:
        text (str): text to scan.
        pcfg (dict): provider block.

    Outputs:
        list[dict]: designation as written, start offset, base, edition,
            edition_year, french; for an IP code also 'ip' with the meaning
            of each digit, and 'note' when the code belongs to another standard.
    --------------------------------------------------------------------------
    """
    out = []
    for m in re.finditer(pcfg["designation_pattern"], text):
        if m.start() > 0 and text[m.start() - 1] == "/":
            continue
        norm = normalize(m.group(0), pcfg)
        if norm is None:
            continue
        out.append({"designation": clean(m.group(0)), "start": m.start(), "base": norm["base"],
                    "edition": None, "edition_year": norm["edition_year"],
                    "french": norm["french"]})
    for m in re.finditer(pcfg["ip_pattern"], text):
        ip = _ip_from_match(m, pcfg)
        out.append({"designation": m.group(0), "start": m.start(), "base": ip["standard"],
                    "edition": None, "edition_year": None, "french": False, "ip": ip,
                    "note": ip["note"]})
    return sorted(out, key=lambda e: e["start"])


def _year(date: str | None) -> int | None:
    m = re.match(r"\s*((?:19|20)\d\d)", date or "")
    return int(m.group(1)) if m else None


def _edition_number(key: str) -> int:
    """'v2' -> 2: the lifecycle keys of the page name the editions."""
    digits = re.sub(r"\D", "", key)
    return int(digits) if digits else 0


def parse_product(html: str, url: str, pcfg: dict[str, Any],
                  options: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read one IEC webstore product page into the provider-neutral record:
        identification, details table, edition history and status, the
        abstract as scope, the edition under development, related
        publications, and the IP codes asked for.

    Details:
        The status is read from the page's lifecycle data: the edition this
        page belongs to is current when it is the newest edition and its main
        publication is PUBLISHED; an older edition, or one whose main
        publication is REVISED, REPLACED or WITHDRAWN, is withdrawn.

    Inputs:
        html (str): page source.
        url (str): the page URL (the canonical og:url wins when present).
        pcfg (dict): provider block.
        options (dict | None): 'ip' (an ip_code dict) to record the IP code
            the page was fetched for.

    Outputs:
        dict: the record (schema, provider, kind, key, designation, base,
            french, edition, title, languages, year, publisher, pages, status,
            status_word, edition_history, preface_scope, related, url, and the
            IEC fields publication_date, stability_date, isbn, ics,
            under_development, ip_codes).

    Raises:
        ParseError: no reference number, no title, or a reference that is not
            an IEC designation.
    --------------------------------------------------------------------------
    """
    root = parse_html(html)
    ref_node = root.find(cls="reference-number")
    if ref_node is None or not ref_node.text():
        raise ParseError("no reference number (div.reference-number)")
    designation = ref_node.text()
    norm = normalize(designation, pcfg)
    if norm is None or "ip" in norm:
        raise ParseError("reference %r is not an IEC designation" % designation)
    title_node = root.find(cls="publication-title")
    if title_node is None or not title_node.text():
        raise ParseError("no title (div.publication-title) for %r" % designation)
    og = root.find(tag="meta", pred=lambda n: n.attrs.get("property") == "og:url")
    page_url = (og.attrs.get("content") if og is not None else "") or url

    # The details sit in two tables of label/value rows (measured: Publication
    # date, Edition, ICS, Stability date, ISBN number, Pages, File size).
    details: dict[str, str] = {}
    for table in root.find_all(tag="table", cls="iec-table"):
        for tr in table.find_all(tag="tr"):
            tds = tr.find_all(tag="td")
            if len(tds) >= 2 and tds[0].text():
                details[tds[0].text().lower()] = tds[1].text()
    pub_date = details.get("publication date")
    pages = [int(n) for n in re.findall(r"\d+", details.get("pages", ""))][:1]
    desc = root.find(id_="product-description")
    scope = desc.text() if desc is not None else ""

    # Lifecycle data: one entry per edition ('v1', 'v2' ...), each with a main
    # publication and its versions (corrigenda, consolidated versions).
    lifecycles = embedded_json(html, "lifecycles:") or {}
    page_id = None
    m = re.search(r"/publication/(\d+)", page_url)
    if m:
        page_id = m.group(1)
    latest = max(lifecycles, key=_edition_number) if lifecycles else None
    own = None
    for key, cycle in lifecycles.items():
        ids = {str(cycle.get("main", {}).get("id"))}
        ids |= {str(v.get("id")) for v in cycle.get("versions", [])}
        if page_id in ids:
            own = key
    status, status_word = "unknown", ""
    if own is not None:
        status_word = str(lifecycles[own].get("main", {}).get("status", ""))
        status = status_from_words(status_word, pcfg["status_words"])
        if status == "current" and own != latest:
            status = "withdrawn"  # an older edition stays PUBLISHED on its own page
    history = []
    for key in sorted(lifecycles, key=_edition_number, reverse=True):
        main = lifecycles[key].get("main", {})
        word = str(main.get("status", ""))
        hist_status = status_from_words(word, pcfg["status_words"])
        if hist_status == "current" and key != latest:
            hist_status = "withdrawn"
        history.append({"year": _year(main.get("publication_date")), "status_word": word,
                        "status": hist_status, "designation": main.get("reference", ""),
                        "url": urljoin(pcfg["catalogue_base"],
                                       "/en/publication/%s" % main.get("id", ""))})

    # The next edition in preparation, when the page announces one: a contract
    # signed now may meet it before delivery.
    under = embedded_json(html, "underDevelopmentProduct:")
    under_development = None
    if isinstance(under, dict) and str(under.get("in_progress")).lower() == "true":
        under_development = {k: under.get(k) for k in ("reference", "edition", "stage",
                                                       "forecast_pub_date")}

    related = []
    rel_at = html.find("initProductRelatedPub_")
    rel = embedded_json(html[html.find("return", rel_at):], "return") if rel_at >= 0 else None
    for item in rel if isinstance(rel, list) else []:
        if not isinstance(item, dict):
            continue
        word = str(item.get("status", ""))
        related.append({"designation": item.get("reference", ""), "title": "",
                        "status_word": word,
                        "status": status_from_words(word, pcfg["status_words"]),
                        "url": str(item.get("url", ""))})

    year = _year(pub_date) or norm["edition_year"]
    record = {"schema": "engineering-standard/1", "provider": PROVIDER, "kind": "standard",
              "key": make_key(pcfg["key_prefix"], year, norm["base"]),
              "designation": designation, "base": norm["base"], "french": False,
              "edition": details.get("edition"), "title": title_node.text(), "languages": None,
              "year": year, "publisher": "IEC", "pages": pages, "status": status,
              "status_word": status_word, "edition_history": history,
              "preface_scope": scope, "related": related, "url": page_url,
              "publication_date": pub_date, "stability_date": details.get("stability date"),
              "isbn": details.get("isbn number"), "ics": details.get("ics"),
              "under_development": under_development, "ip_codes": {}}
    ip = (options or {}).get("ip")
    if ip:
        record["ip_codes"][ip["code"]] = ip
    return record


def parse_search(html: str, url: str, pcfg: dict[str, Any]) -> list[dict[str, Any]]:
    """The IEC search page holds no result without a browser: no search here."""
    raise ParseError("the IEC adapter has no search: " + NO_URL_HINT)
