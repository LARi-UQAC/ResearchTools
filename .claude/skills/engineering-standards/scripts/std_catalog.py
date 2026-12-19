# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-10

"""
std_catalog - read a standards body's public catalogue with the ResearchTools browser and
write one evidence record per standard (docs/refs/<key>.json).

Subcommands:
    search <query>                 list catalogue results (standards bodies with a search)
    fetch <designation|url>        write the record of one standard or consolidated law
    related <designation|url|json> follow the related products, bounded by depth and count
    pdf <url> --designation D      download an official law PDF and write its record
    ingest <saved page> --url U    parse a page saved by the session browser (fallback)

A provider whose block sets http_first (IEC, IEEE, ISED: measured to answer a plain request)
is read first by a plain HTTPS request that names this tool with a generic user agent
(http_user_agent: no browser is imitated, no person or organisation is named), and that
follows a redirect only to an allowed host. When it fails, or for the other providers, the
browser is the one of scopus/browser_fetch.py: installed Chrome through Playwright, with
the persistent ResearchTools profile (its cookie history). It escalates through the
configured attempts: a first attempt in the background, then the fallbacks. When every
attempt fails it stops and names each failure (R8); nothing is ever written from a page
that did not load. No stealth, no anti-detection, no PDF.

Exit codes (R12): 0 done, 1 a page could not be read or nothing matched, 2 refusal
(bad argument, unknown provider, foreign host, missing configuration).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import importlib
import json
import logging
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlparse

from std_common import (ConfigError, ParseError, check_adapter_keys, check_key,
                        configure_streams, contained_path, load_config, provider_config,
                        write_json_atomic)

logger = logging.getLogger(__name__)

# Sibling skills reused rather than forked (R18): the browser of scopus, the validated
# PDF download of form-service, the PDF text reader of extract-statistic.
_SKILLS = Path(__file__).resolve().parents[2]
_SCOPUS_SCRIPTS = _SKILLS / "scopus" / "scripts"
_FORM_SCRIPTS = _SKILLS / "form-service" / "scripts"
_EXTRACT_SCRIPTS = _SKILLS / "extract-statistic" / "scripts"


def _sibling(folder: Path, module: str) -> Any:
    """Import a module of a sibling skill by putting its scripts folder on sys.path."""
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
    return importlib.import_module(module)


class CatalogError(Exception):
    """A catalogue page could not be read after every attempt, or nothing matched."""


class RefusalError(Exception):
    """The request itself is refused (foreign host, bad argument)."""


class HttpBlocked(Exception):
    """The site refused the plain request (HTTP 401, 403, 429 or a block page)."""


def allowed_hosts(pcfg: dict[str, Any]) -> set[str]:
    """The hosts a provider may be read from: its catalogue host and allowed_hosts."""
    return {urlparse(pcfg["catalogue_base"]).netloc} | set(pcfg.get("allowed_hosts", []))


class _RedirectGuard(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to an https URL on an allowed host (R24)."""

    def __init__(self, hosts: set[str]) -> None:
        super().__init__()
        self.hosts = hosts

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any,
                         newurl: str) -> Any:
        target = urlparse(newurl)
        # Checked before the redirect is followed, so no request ever reaches a
        # host the provider block does not name.
        if target.scheme != "https" or target.netloc not in self.hosts:
            raise urllib.error.HTTPError(newurl, code, "redirect to a host that is not allowed: "
                                         "%s" % target.netloc, headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _charset(content_type_charset: str | None, raw: bytes) -> str:
    """The page encoding: the HTTP header first, then the meta tag, then UTF-8."""
    if content_type_charset:
        return content_type_charset
    m = re.search(rb'<meta[^>]+charset=["\']?([A-Za-z0-9_-]+)', raw[:4096])
    return m.group(1).decode("ascii") if m else "utf-8"


def http_get(url: str, *, hosts: set[str], user_agent: str, timeout: float,
             max_bytes: int) -> tuple[str, str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read one page with a plain HTTPS request.

    Details:
        One request, no retry (R10): a failure is handed to the browser
        attempts by the caller. The user agent names this tool generically;
        no browser is imitated. Redirects are followed only to an allowed
        host, and the final URL is checked again.

    Inputs:
        url (str): page URL, https on an allowed host.
        hosts (set[str]): hosts the request and its redirects may reach.
        user_agent (str): the configured generic client name.
        timeout (float): seconds for the whole request.
        max_bytes (int): largest answer read.

    Outputs:
        (text, final_url): the decoded page and the URL it was read from.

    Raises:
        HttpBlocked: HTTP 401, 403 or 429.
        CatalogError: another HTTP error, a network error, a foreign final
            host, or an answer larger than max_bytes.
    --------------------------------------------------------------------------
    """
    opener = urllib.request.build_opener(_RedirectGuard(hosts))
    request = urllib.request.Request(url, headers={"User-Agent": user_agent})
    try:
        with opener.open(request, timeout=timeout) as resp:
            raw = resp.read(max_bytes + 1)
            final = resp.geturl()
            charset = resp.headers.get_content_charset()
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 429):
            raise HttpBlocked("HTTP %d" % exc.code) from None
        raise CatalogError("HTTP %d: %s" % (exc.code, exc.reason)) from None
    except (urllib.error.URLError, OSError) as exc:
        raise CatalogError("network error: %s" % exc) from None
    if len(raw) > max_bytes:
        raise CatalogError("answer larger than %d bytes" % max_bytes)
    final_parts = urlparse(final)
    if final_parts.scheme != "https" or final_parts.netloc not in hosts:
        raise CatalogError("final URL %s is not on an allowed host" % final)
    return raw.decode(_charset(charset, raw), errors="replace"), final


def load_adapter(pcfg: dict[str, Any]) -> Any:
    """
    --------------------------------------------------------------------------
    Purpose:
        Import the parser module the provider block names (std_<name>).

    Inputs:
        pcfg (dict): provider block (parser).

    Outputs:
        module: the adapter, with parse_product, parse_search, normalize.

    Raises:
        ConfigError: the provider block lacks a key the adapter needs.
    --------------------------------------------------------------------------
    """
    adapter = importlib.import_module(pcfg["parser"])
    check_adapter_keys(adapter, pcfg, pcfg["parser"])
    return adapter


class _FreshContext:
    """A context on a fresh profile that closes its own browser with it."""

    def __init__(self, browser: Any) -> None:
        self._browser = browser
        self._ctx = browser.new_context()

    @property
    def pages(self) -> list[Any]:
        return self._ctx.pages

    def new_page(self) -> Any:
        return self._ctx.new_page()

    def close(self) -> None:
        try:
            self._ctx.close()
        finally:
            self._browser.close()


def _default_launcher() -> tuple[Callable[[bool, bool], Any], Callable[[], None]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the launcher on browser_fetch.py: the same Chrome channel, the
        same persistent ResearchTools profile and its fallback to the bundled
        Chromium; or, for an attempt with fresh_profile, the same Chrome with
        an empty profile that is discarded when the attempt ends.

    Inputs:
        None

    Outputs:
        (launch, stop): launch(headed, fresh) returns a context; stop() ends
            Playwright.

    Raises:
        CatalogError: Playwright is not installed, or browser-fetch.json
            cannot be read.
    --------------------------------------------------------------------------
    """
    try:
        bf = _sibling(_SCOPUS_SCRIPTS, "browser_fetch")  # R18: reuse, never fork
    except ImportError as exc:
        raise CatalogError("cannot import scopus/scripts/browser_fetch.py (%s)" % exc) from None
    if not getattr(bf, "_PW_OK", False):
        raise CatalogError("playwright is not installed in this interpreter: "
                           "pip install -r .claude/skills/scopus/scripts/requirements.txt")
    try:
        bf_cfg = bf.load_config()
    except Exception as exc:  # BrowserConfigError, named by its own message
        raise CatalogError("browser-fetch.json: %s" % exc) from None
    pw = bf.sync_playwright().start()

    def launch(headed: bool, fresh: bool) -> Any:
        if not fresh:
            return bf._launch_context(pw, bf_cfg, headed)  # shared launcher, see browser_fetch
        kwargs: dict[str, Any] = {"headless": not headed}
        if bf_cfg["channel"]:
            kwargs["channel"] = bf_cfg["channel"]
        return _FreshContext(pw.chromium.launch(**kwargs))

    return launch, pw.stop


class Browser:
    """
    One browser for a run, escalating through the configured attempts.

    The level only goes up: once the background attempt failed on one page, the
    next pages start from the attempt that worked.
    """

    def __init__(self, cfg: dict[str, Any], *, launcher: Callable[[bool, bool], Any] | None = None,
                 stopper: Callable[[], None] | None = None,
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic,
                 http_getter: Callable[..., tuple[str, str]] | None = None) -> None:
        self.cfg = cfg
        self._launcher = launcher
        self._stopper = stopper
        self._sleep = sleep
        self._clock = clock
        self._http_getter = http_getter or http_get
        self.level = 0
        self._ctx = None
        self._mode: tuple[bool, bool] | None = None
        self._pages_read = 0
        # Set once a site refused the plain request: the next pages of the run go
        # straight to the browser instead of paying the same refusal again.
        self._http_blocked = False
        self.log: list[dict[str, Any]] = []

    def _launch(self, headed: bool, fresh: bool) -> Any:
        if self._launcher is None:
            self._launcher, self._stopper = _default_launcher()
        return self._launcher(headed, fresh)

    def _close_ctx(self) -> None:
        if self._ctx is not None:
            try:
                self._ctx.close()
            except Exception:  # a dead window is already closed
                pass
        self._ctx = None
        self._mode = None

    def close(self) -> None:
        """Close the browser and stop Playwright."""
        self._close_ctx()
        if self._stopper is not None:
            try:
                self._stopper()
            finally:
                self._stopper = None

    def _blocked(self, title: str) -> bool:
        low = (title or "").lower()
        return any(m in low for m in self.cfg["block_title_markers"])

    def _http_page(self, url: str, marker: str, pcfg: dict[str, Any]) -> str:
        """
        ----------------------------------------------------------------------
        Purpose:
            Read a page with the plain request and check it is the page asked
            for: not a block page, and holding its expected marker.

        Inputs:
            url (str): page URL.
            marker (str): text the page must contain.
            pcfg (dict): provider block (allowed hosts).

        Outputs:
            str: the page source.

        Raises:
            HttpBlocked: a refusal status or a block page title.
            CatalogError: any other failure, or a page without its marker.
        ----------------------------------------------------------------------
        """
        html, _final = self._http_getter(url, hosts=allowed_hosts(pcfg),
                                         user_agent=self.cfg["http_user_agent"],
                                         timeout=self.cfg["nav_timeout_s"],
                                         max_bytes=self.cfg["http_max_bytes"])
        m = re.search(r"<title[^>]*>([^<]*)", html, re.I)
        title = m.group(1) if m else ""
        if self._blocked(title):
            raise HttpBlocked("block page: %s" % title.strip())
        if marker not in html:
            raise CatalogError("page read without its marker %r (title %r)" % (marker, title))
        return html

    def get(self, url: str, marker: str, pcfg: dict[str, Any] | None = None
            ) -> tuple[str, str]:
        """
        ----------------------------------------------------------------------
        Purpose:
            Return the HTML of one catalogue page: by a plain request first
            when the provider allows it, then escalating through the browser
            attempts until the page loads with its expected marker.

        Inputs:
            url (str): page URL.
            marker (str): a class name the loaded page must contain.
            pcfg (dict | None): provider block: http_first, page_delay_s (a
                provider's own pause, ISED asks 10 s in its robots.txt) and
                allowed hosts. None keeps the browser-only behaviour.

        Outputs:
            (html, attempt_name): the page source and the attempt that read it
            ('http' for the plain request). Appends one entry per try to
            self.log.

        Raises:
            CatalogError: every remaining attempt failed; the message lists them.
        ----------------------------------------------------------------------
        """
        pcfg = pcfg or {}
        # A pause between two pages keeps the reader polite; the first page of a
        # run has nothing to wait for.
        if self._pages_read:
            self._sleep(pcfg.get("page_delay_s", self.cfg["page_delay_s"]))
        failures = []
        if pcfg.get("http_first") and not self._http_blocked:
            try:
                html = self._http_page(url, marker, pcfg)
                self.log.append({"url": url, "attempt": "http", "ok": True})
                self._pages_read += 1
                return html, "http"
            except (HttpBlocked, CatalogError) as exc:
                reason = "%s: %s" % (type(exc).__name__, str(exc)[:200])
                self.log.append({"url": url, "attempt": "http", "ok": False, "reason": reason})
                failures.append("http -> " + reason)
                logger.warning("[STD] plain request failed on %s: %s", url, reason)
                if isinstance(exc, HttpBlocked):
                    self._http_blocked = True
        attempts = self.cfg["attempts"]
        while self.level < len(attempts):
            att = attempts[self.level]
            try:
                # A new window only when the attempt asks for another mode
                # (headless or visible, ResearchTools profile or fresh one); the
                # pages of one attempt share its window and its cookies.
                mode = (bool(att["headed"]), bool(att["fresh_profile"]))
                if self._ctx is None or self._mode != mode:
                    self._close_ctx()
                    self._ctx = self._launch(*mode)
                    self._mode = mode
                page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
                page.goto(url, timeout=int(self.cfg["nav_timeout_s"] * 1000),
                          wait_until="domcontentloaded")
                self._sleep(att["settle_s"])
                title = page.title()
                # Only an attempt with a human window waits: the owner clears the
                # check by hand in the visible window. The script never tries to
                # pass a check by itself.
                if self._blocked(title) and att["human_window_s"]:
                    logger.warning("[STD] %s blocked (%s): clear the check in the browser "
                                   "window, waiting up to %ss", url, title, att["human_window_s"])
                    deadline = self._clock() + att["human_window_s"]
                    while self._blocked(title) and self._clock() < deadline:
                        self._sleep(self.cfg["poll_s"])
                        title = page.title()
                if self._blocked(title):
                    raise CatalogError("blocked page: %s" % title)
                html = page.content()
                # A page without its expected marker (an error page, a half-loaded
                # page) fails the attempt, so no empty record is ever written.
                if marker not in html:
                    raise CatalogError("page loaded without its marker %r (title %r)"
                                       % (marker, title))
                self.log.append({"url": url, "attempt": att["name"], "ok": True})
                self._pages_read += 1
                return html, att["name"]
            except Exception as exc:  # any failure escalates to the next attempt
                # The level never goes back down: the next pages of the run start
                # from the attempt that is still possible, which avoids paying the
                # same blocked attempt again on every page.
                reason = "%s: %s" % (type(exc).__name__, str(exc)[:200])
                self.log.append({"url": url, "attempt": att["name"], "ok": False,
                                 "reason": reason})
                failures.append("%s -> %s" % (att["name"], reason))
                logger.warning("[STD] attempt %s failed on %s: %s", att["name"], url, reason)
                self._close_ctx()
                self.level += 1
        raise CatalogError("every attempt failed on %s: %s" % (url, "; ".join(failures)
                                                                   or "no attempt left"))


def _check_host(url: str, pcfg: dict[str, Any]) -> str:
    """Refuse a URL that is not https on one of the provider's hosts (R24)."""
    hosts = allowed_hosts(pcfg)
    got = urlparse(url)
    if got.scheme != "https" or got.netloc not in hosts:
        raise RefusalError("refused URL %s: only https on %s is read"
                           % (url, ", ".join(sorted(hosts))))
    return url


def search(browser: Browser, adapter: Any, pcfg: dict[str, Any], query: str,
           limit: int) -> list[dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Run a catalogue search and return the result cards.

    Inputs:
        browser (Browser): the run's browser.
        adapter (module): provider parser.
        pcfg (dict): provider block.
        query (str): keywords or a designation.
        limit (int): maximum results returned.

    Outputs:
        list[dict]: result cards (see the adapter's parse_search).

    Raises:
        RefusalError: the provider has no catalogue search (laws are found by
            a web search in the session).
    --------------------------------------------------------------------------
    """
    if not getattr(adapter, "HAS_SEARCH", False):
        raise RefusalError("provider %s has no catalogue search: identify the text by a web "
                           "search, then fetch it by citation" % adapter.PROVIDER)
    url = pcfg["catalogue_base"] + pcfg["search_path"].format(query=quote(query.strip()))
    html, _ = browser.get(url, pcfg["expected_markers"]["search"], pcfg)
    cards = adapter.parse_search(html, url, pcfg)
    # A body whose list page holds every standard (ISED) filters the cards here;
    # a catalogue search (CSA) already answered the query.
    if hasattr(adapter, "filter_cards"):
        cards = adapter.filter_cards(cards, query, pcfg)
    return cards[:limit]


def pick(cards: list[dict[str, Any]], wanted: dict[str, Any], lang: str) -> dict[str, Any] | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Choose the card of the wanted standard: a standard card with the same
        base, the same edition when one was asked, the French edition first
        for a French report.

    Inputs:
        cards (list[dict]): search results.
        wanted (dict): normalized designation asked (base, edition_year).
        lang (str): 'fr' or 'en'.

    Outputs:
        dict | None: the chosen card, None when no card has that base.
    --------------------------------------------------------------------------
    """
    # Training courses and other products share the base (a course "Based on CSA
    # Z432"): only standard cards with the same base are candidates.
    pool = [c for c in cards if c["is_standard"] and c["base"] == wanted["base"]]
    if wanted.get("edition_year"):
        same = [c for c in pool if c["edition_year"] == wanted["edition_year"]]
        # An edition the catalogue no longer lists falls back to the other
        # editions; the report check then flags the withdrawn edition.
        pool = same or pool
    if not pool:
        return None
    # Language of the report first (the F mark is the French edition), then the
    # newest publication year.
    pool.sort(key=lambda c: (c["french"] != (lang == "fr"), -(c["year"] or 0)))
    return pool[0]


def fetch_record(browser: Browser, adapter: Any, pcfg: dict[str, Any], target: str,
                 lang: str, cfg: dict[str, Any],
                 options: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the page of one standard or one consolidated law, from its URL or
        its designation.

    Details:
        An adapter with product_url (laws) builds the page URL from the
        citation directly; an adapter with a catalogue search (standards)
        goes through search and pick.

    Inputs:
        browser (Browser), adapter (module), pcfg (dict): as for search.
        target (str): URL or designation (CSA Z432, RLRQ, c. P-39.1, Loi 25 ...).
        lang (str): report language, picks the French or English edition.
        cfg (dict): loaded configuration (search_limit).
        options (dict | None): passed to the adapter's parse_product (the law
            articles to keep: 'articles', 'amending').

    Outputs:
        dict: the record, with 'attempt' set to the attempt that read it.

    Raises:
        RefusalError: a URL on another host, or a text that is not a designation.
        CatalogError: no matching standard, or the page could not be read.
    --------------------------------------------------------------------------
    """
    if target.lower().startswith("http"):
        url = _check_host(target, pcfg)
    else:
        wanted = adapter.normalize(target, pcfg)
        if wanted is None:
            raise RefusalError("%r is not a designation of provider %s" % (target, pcfg["key_prefix"]))
        if wanted.get("ip"):
            # An IP code is fetched as the standard that defines it; the code and
            # the meaning of its digits are kept in the record.
            options = dict(options or {}, ip=wanted["ip"])
        if hasattr(adapter, "product_url"):
            url = adapter.product_url(wanted, pcfg)
            if url is None:
                # Why there is nothing to fetch: an IP code of another standard
                # (IP69K), a page to find by a web search (IEC, IEEE), or an
                # annual act whose text is its PDF (laws).
                hint = wanted.get("hint") or getattr(
                    adapter, "NO_URL_HINT", "it has no consolidated page: use the pdf command "
                                            "with its official PDF URL")
                raise RefusalError("%s: %s" % (wanted["base"], hint))
        else:
            cards = search(browser, adapter, pcfg, wanted["base"], cfg["search_limit"])
            card = pick(cards, wanted, lang)
            if card is None:
                raise CatalogError("no standard %s in the catalogue (%d results read)"
                                   % (target, len(cards)))
            url = _check_host(card["url"], pcfg)
    html, attempt = browser.get(url, pcfg["expected_markers"]["product"], pcfg)
    record = adapter.parse_product(html, url, pcfg, options)
    record["attempt"] = attempt
    return record


def related_records(browser: Browser, adapter: Any, pcfg: dict[str, Any],
                    start: dict[str, Any], depth: int, limit: int) -> list[dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Follow the related products of a record, breadth first, bounded by
        depth and by the number of pages read.

    Inputs:
        browser (Browser), adapter (module), pcfg (dict): as for search.
        start (dict): the starting record.
        depth (int): 1 reads the related products of start only.
        limit (int): maximum product pages read.

    Outputs:
        list[dict]: the records read, in reading order. A related product whose
            page fails is recorded as {'url', 'error'} and the walk continues.
    --------------------------------------------------------------------------
    """
    # Breadth first, so the products closest to the start page are read first
    # when the page budget runs out.
    seen = {start["url"]}
    # A related entry without a page (an amending act of a law) is not followed.
    frontier = [(r["url"], 1) for r in start.get("related", []) if r.get("url")]
    out: list[dict[str, Any]] = []
    while frontier and len(out) < limit:
        url, level = frontier.pop(0)
        if url in seen or level > depth:
            continue
        seen.add(url)
        try:
            _check_host(url, pcfg)
            html, attempt = browser.get(url, pcfg["expected_markers"]["product"], pcfg)
            rec = adapter.parse_product(html, url, pcfg)
            rec["attempt"] = attempt
        except (CatalogError, ParseError, RefusalError) as exc:
            out.append({"url": url, "error": "%s: %s" % (type(exc).__name__, exc)})
            if isinstance(exc, CatalogError) and browser.level >= len(browser.cfg["attempts"]):
                break  # no attempt left: further pages would fail the same way
            continue
        out.append(rec)
        frontier.extend((r["url"], level + 1) for r in rec.get("related", []) if r.get("url"))
    return out


def save(record: dict[str, Any], out_dir: str, date: str, dry_run: bool) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Stamp the record with its retrieval date and write <out_dir>/<key>.json.

    Inputs:
        record (dict): record from the adapter.
        out_dir (str): evidence folder, for example docs/refs.
        date (str): ISO date of retrieval (injected, R19).
        dry_run (bool): when True, write nothing.

    Outputs:
        str: the path written (or that would be written).

    Raises:
        ValueError: the key is malformed or the path leaves out_dir.
    --------------------------------------------------------------------------
    """
    key = check_key(record["key"])
    record["retrieved"] = date
    path = contained_path(out_dir, key + ".json")
    # The IP codes of a standard accumulate across runs: fetching IP67 after
    # IP65 keeps both in the IEC 60529 record rather than replacing the first.
    if "ip_codes" in record and path.is_file():
        try:
            old = json.loads(path.read_text(encoding="utf-8")).get("ip_codes") or {}
        except (OSError, ValueError, AttributeError):
            old = {}
        record["ip_codes"] = {**old, **record["ip_codes"]}
    if not dry_run:
        write_json_atomic(path, record)
    return str(path)


def _pdf_text(path: str | Path, pages: int) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Text of the first pages of a PDF, through the PyMuPDF that
        extract-statistic already resolves (R18), so this skill declares no
        PDF library of its own.

    Inputs:
        path (str | Path): local PDF.
        pages (int): number of pages read from the start.

    Outputs:
        str: the text, pages joined by new lines.

    Raises:
        CatalogError: PyMuPDF is not installed in this interpreter.
    --------------------------------------------------------------------------
    """
    extract_text = _sibling(_EXTRACT_SCRIPTS, "extract_text")
    lib = getattr(extract_text, "pymupdf", None)
    if lib is None:
        raise CatalogError("PyMuPDF is not installed: cannot read the PDF text "
                           "(pip install -r .claude/skills/extract-statistic/scripts/requirements.txt)")
    doc = lib.open(str(path))
    try:
        return "\n".join(doc[i].get_text() for i in range(min(pages, doc.page_count)))
    finally:
        doc.close()


def download_pdf(url: str, dest: str, hosts: set[str], *, max_bytes: int, timeout: float,
                 opener: Any = None) -> str | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Download one official PDF over https, following a redirect only to an
        allowed host, and write it only when it is a PDF within the size cap.

    Details:
        form-service's fetch_pdf re-checks the scheme on every hop but not the
        host, so a redirect from an allowed host to another one would have been
        recorded as an official act. This keeps the same contract (https only,
        size cap, %PDF magic bytes) and adds the host check on every hop and on
        the final URL (R24). Nothing is written on a refusal. One request, no
        retry (R10).

    Inputs:
        url (str): https URL on one of hosts.
        dest (str): path to write the validated PDF to.
        hosts (set[str]): hosts the request and its redirects may reach.
        max_bytes (int): size ceiling.
        timeout (float): seconds per socket operation.
        opener: an object with open(request, timeout), injected in tests.

    Outputs:
        str | None: dest on success, None on any refusal or failure, each one
            logged with its reason.
    --------------------------------------------------------------------------
    """
    opener = opener or urllib.request.build_opener(_RedirectGuard(hosts))
    request = urllib.request.Request(url)
    try:
        with opener.open(request, timeout=timeout) as resp:
            raw = resp.read(max_bytes + 1)
            final = resp.geturl()
    except (urllib.error.URLError, OSError) as exc:
        logger.warning("[STD] PDF download failed for %s: %s", url, exc)
        return None
    final_parts = urlparse(final)
    if final_parts.scheme != "https" or final_parts.netloc not in hosts:
        logger.warning("[STD] PDF final URL %s is not on an allowed host", final)
        return None
    if len(raw) > max_bytes:
        logger.warning("[STD] PDF from %s is larger than %d bytes", url, max_bytes)
        return None
    if not raw.startswith(b"%PDF-"):
        logger.warning("[STD] %s did not answer a PDF (no %%PDF magic bytes)", url)
        return None
    tmp = Path(dest).with_name(Path(dest).name + ".part")
    tmp.write_bytes(raw)
    tmp.replace(dest)
    return dest


def fetch_annual_pdf(adapter: Any, pcfg: dict[str, Any], url: str, designation: str,
                     out_dir: str, date: str, dry_run: bool,
                     downloader: Callable[[str, str], str | None] | None = None,
                     reader: Callable[[str | Path, int], str] | None = None
                     ) -> tuple[dict[str, Any] | None, str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Download the official PDF of an annual act into the evidence folder
        and write its record (title, assent date, explanatory notes as scope,
        consolidated laws amended as related).

    Details:
        Only an https URL on a host of pdf_hosts is downloaded. The download
        is download_pdf (https and an allowed host re-checked on every redirect
        hop, form-service's size cap, %PDF magic bytes), so a page that is not
        a PDF, or a file from another host, is never written as an official act.

    Inputs:
        adapter (module), pcfg (dict): the law adapter and its block.
        url (str): official PDF URL found by the web search.
        designation (str): the act's citation ('LQ 2021, c. 25' or 'Loi 25').
        out_dir (str): evidence folder.
        date (str): retrieval date.
        dry_run (bool): when True, download and write nothing.
        downloader, reader: injected in tests; default form-service fetch_pdf
            and the extract-statistic PDF reader.

    Outputs:
        (record | None, pdf_path): the record (None on a dry run) and the PDF
            path written or that would be written.

    Raises:
        RefusalError: a foreign host, http, or a citation that is not an act.
        CatalogError: the download was refused or failed.
    --------------------------------------------------------------------------
    """
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc not in pcfg["pdf_hosts"]:
        raise RefusalError("refused PDF URL %s: only https on %s" % (url, ", ".join(pcfg["pdf_hosts"])))
    norm = adapter.normalize(designation, pcfg)
    if norm is None or norm["kind"] != "annual":
        raise RefusalError("%r is not an annual act citation (LQ year, c. n)" % designation)
    key = check_key(adapter.make_key(norm["base"], pcfg))
    pdf_path = contained_path(out_dir, key + ".pdf")
    if dry_run:
        return None, str(pdf_path)
    if downloader is None:
        # The limits are form-service's own (one owner for the ingest contract), the
        # host check on every redirect hop is this module's (R24).
        ingest = _sibling(_FORM_SCRIPTS, "pdf_ingest")
        hosts = set(pcfg["pdf_hosts"])

        def downloader(src: str, dest: str) -> str | None:
            return download_pdf(src, dest, hosts, max_bytes=ingest.MAX_PDF_BYTES,
                                timeout=ingest.REQUEST_TIMEOUT_S)
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    if downloader(url, str(pdf_path)) is None:
        raise CatalogError("download refused or failed for %s (see the log line above)" % url)
    text = (reader or _pdf_text)(pdf_path, pcfg["annual_pages_read"])
    record = adapter.parse_annual_text(text, url, pcfg, designation)
    record["attempt"] = "http"
    record["pdf"] = pdf_path.name
    record["sha256"] = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    save(record, out_dir, date, dry_run=False)
    return record, str(pdf_path)


def _options(args: argparse.Namespace) -> dict[str, Any]:
    """The law options of the command line: articles to keep and amending act."""
    articles = [a.strip() for a in (getattr(args, "articles", None) or "").split(",") if a.strip()]
    return {"articles": articles, "amending": getattr(args, "amending", None)}


def _summary(rec: dict[str, Any]) -> dict[str, Any]:
    if "error" in rec:
        return rec
    out = {k: rec.get(k) for k in ("key", "designation", "title", "year", "status", "url",
                                   "attempt")}
    if rec.get("kind") == "law":
        out["articles_kept"] = sorted(rec.get("articles", {}), key=_article_sort)
        out["consolidated_to"] = rec.get("consolidated_to")
    # Body-specific facts worth seeing in the report: the issue of an ICES, the
    # store link an IEEE standard is cited from, the IP codes and the edition
    # under development of an IEC standard.
    for extra in ("status_word", "issue", "cite_url", "ip_codes", "under_development"):
        if rec.get(extra):
            out[extra] = rec[extra]
    return out


def _article_sort(number: str) -> tuple:
    """Sort article numbers as numbers: 3.3 before 8.1 before 10."""
    return tuple(int(p) if p.isdigit() else 0 for p in re.split(r"\.", number))


def read_saved_page(path: str | Path) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read a page saved by the session browser. The Playwright MCP writes
        the result of document.documentElement.outerHTML as a JSON string
        (quotes escaped), so a file that starts with a quote is decoded first;
        any other file is taken as raw HTML.

    Inputs:
        path (str | Path): saved file.

    Outputs:
        str: the HTML source.
    --------------------------------------------------------------------------
    """
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    stripped = text.lstrip()
    if stripped.startswith('"'):
        try:
            decoded = json.loads(stripped)
        except ValueError:
            return text  # not a JSON string after all: keep the raw text
        if isinstance(decoded, str):
            return decoded
    return text


def _ingest(args: argparse.Namespace, adapter: Any, pcfg: dict[str, Any], date: str) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Fallback C made deterministic: parse a page the session browser saved
        to a file, and write the same record as fetch, with attempt 'manual'.

    Inputs:
        args (Namespace): html_file, url, kind, out_dir, dry_run.
        adapter (module), pcfg (dict): provider parser and block.
        date (str): retrieval date.

    Outputs:
        int: 0 done, 1 parse failure, 2 refusal. Prints the JSON report.
    --------------------------------------------------------------------------
    """
    report: dict[str, Any] = {"ok": True, "command": "ingest", "kind": args.kind}
    try:
        url = _check_host(args.url, pcfg)
        html = read_saved_page(args.html_file)
    except (RefusalError, OSError) as exc:
        print(json.dumps({"ok": False, "refused": str(exc)}, ensure_ascii=False))
        return 2
    try:
        if args.kind == "search":
            report["results"] = adapter.parse_search(html, url, pcfg)
        else:
            if not args.out_dir:
                print(json.dumps({"ok": False, "refused": "--out-dir is required for a product"}))
                return 2
            rec = adapter.parse_product(html, url, pcfg, _options(args))
            rec["attempt"] = "manual"
            report["path"] = save(rec, args.out_dir, date, args.dry_run)
            report["record"] = _summary(rec)
            report["dry_run"] = args.dry_run
    except (ParseError, ValueError, OSError) as exc:
        report.update(ok=False, error="%s: %s" % (type(exc).__name__, exc))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _pdf(args: argparse.Namespace, adapter: Any, pcfg: dict[str, Any], date: str) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        The pdf command: download an official law PDF and write its record.

    Inputs:
        args (Namespace): url, designation, out_dir, dry_run.
        adapter (module), pcfg (dict): the law adapter and its block.
        date (str): retrieval date.

    Outputs:
        int: 0 done, 1 failure, 2 refusal. Prints the JSON report.
    --------------------------------------------------------------------------
    """
    if not hasattr(adapter, "parse_annual_text"):
        print(json.dumps({"ok": False, "refused": "provider %s publishes no law PDF"
                          % adapter.PROVIDER}, ensure_ascii=False))
        return 2
    report: dict[str, Any] = {"ok": True, "command": "pdf", "dry_run": args.dry_run}
    try:
        record, path = fetch_annual_pdf(adapter, pcfg, args.url, args.designation, args.out_dir,
                                        date, args.dry_run)
    except RefusalError as exc:
        print(json.dumps({"ok": False, "refused": str(exc)}, ensure_ascii=False))
        return 2
    except (CatalogError, ParseError, ValueError, OSError) as exc:
        report.update(ok=False, error="%s: %s" % (type(exc).__name__, exc))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1
    report["pdf"] = path
    if record is not None:
        report["record"] = _summary(record)
        report["related"] = [r["designation"] for r in record["related"]]
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Command line entry. Prints one JSON report on stdout (R17).

    Inputs:
        argv (list[str] | None): arguments, sys.argv[1:] when None.

    Outputs:
        int: 0 done, 1 failure, 2 refusal (R12).
    --------------------------------------------------------------------------
    """
    configure_streams()
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--provider", default="csa")
    ap.add_argument("--config", default=None, help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=None)
    for name in ("fetch", "related"):
        p = sub.add_parser(name)
        p.add_argument("target")
        p.add_argument("--out-dir", required=True)
        p.add_argument("--lang", choices=("fr", "en"), default="fr")
        p.add_argument("--date", default=None, help="retrieval date, default today")
        p.add_argument("--dry-run", action="store_true")
        if name == "related":
            p.add_argument("--depth", type=int, default=None)
            p.add_argument("--max", type=int, default=None)
    g = sub.add_parser("ingest", help="parse a page saved by the session browser (fallback)")
    g.add_argument("html_file")
    g.add_argument("--url", required=True, help="the URL the page was saved from")
    g.add_argument("--kind", choices=("product", "search"), default="product")
    g.add_argument("--out-dir", default=None)
    g.add_argument("--date", default=None)
    g.add_argument("--dry-run", action="store_true")
    # Law options: the text of these articles goes into the record ('35-41,3.3'),
    # and every article an amending act touched ('Loi 25' or 'LQ 2021, c. 25').
    for p in (sub.choices["fetch"], g):
        p.add_argument("--articles", default=None, help="articles to keep, e.g. 35-41,3.3")
        p.add_argument("--amending", default=None, help="keep every article this act touched")
    d = sub.add_parser("pdf", help="download an official law PDF and write its record")
    d.add_argument("url")
    d.add_argument("--designation", required=True, help="e.g. 'LQ 2021, c. 25' or 'Loi 25'")
    d.add_argument("--out-dir", required=True)
    d.add_argument("--date", default=None)
    d.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    try:
        cfg = load_config(args.config)
        pcfg = provider_config(cfg, args.provider)
        adapter = load_adapter(pcfg)
    except (ConfigError, ImportError) as exc:
        print(json.dumps({"ok": False, "refused": str(exc)}, ensure_ascii=False))
        return 2
    date = getattr(args, "date", None) or _dt.date.today().isoformat()
    if args.cmd == "ingest":
        return _ingest(args, adapter, pcfg, date)
    if args.cmd == "pdf":
        return _pdf(args, adapter, pcfg, date)
    browser = Browser(cfg)
    report: dict[str, Any] = {"ok": True, "command": args.cmd, "provider": args.provider}
    try:
        if args.cmd == "search":
            report["results"] = search(browser, adapter, pcfg, args.query,
                                       cfg["search_limit"] if args.limit is None
                                       else args.limit)
        elif args.cmd == "fetch":
            rec = fetch_record(browser, adapter, pcfg, args.target, args.lang, cfg,
                               _options(args))
            # Saved first, so the report shows the record as written (the IP codes
            # of earlier runs merged in).
            report["path"] = save(rec, args.out_dir, date, args.dry_run)
            report["record"] = _summary(rec)
            report["dry_run"] = args.dry_run
        else:
            target = args.target
            if target.lower().endswith(".json"):
                start = json.loads(Path(target).read_text(encoding="utf-8"))
            else:
                start = fetch_record(browser, adapter, pcfg, target, args.lang, cfg)
                save(start, args.out_dir, date, args.dry_run)
            # `is None`, not `or`: an explicit 0 is a request, not a missing value.
            recs = related_records(
                browser, adapter, pcfg, start,
                cfg["related_depth"] if args.depth is None else args.depth,
                cfg["related_max"] if args.max is None else args.max)
            report["start"] = _summary(start)
            report["related"] = []
            for rec in recs:
                entry = _summary(rec)
                if "error" not in rec:
                    entry["path"] = save(rec, args.out_dir, date, args.dry_run)
                report["related"].append(entry)
            report["dry_run"] = args.dry_run
    except RefusalError as exc:
        report.update(ok=False, refused=str(exc))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2
    except (CatalogError, ParseError, ValueError, OSError) as exc:
        report.update(ok=False, error="%s: %s" % (type(exc).__name__, exc),
                      fallback="read the page with the Playwright MCP and write the same "
                               "record with attempt 'manual' (SKILL.md, Fallback)")
        report["attempts"] = browser.log
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1
    finally:
        browser.close()
    report["attempts"] = browser.log
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
