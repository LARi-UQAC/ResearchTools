# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-10

"""
Offline tests of the IEC, IEEE and ISED adapters of engineering-standards, of the plain
HTTP attempt in std_catalog, and of the std_refs parts they touch (IP codes, ICES issues,
the IEEE store link as citation URL).

No network and no browser: the pages are fictitious, laid out like the live pages read on
2026-12-10 (fictitious numbers and titles, R34), and the HTTP getter and the browser are
fakes. The IP code tests use the shipped configuration, whose known page for IEC 60529 is
the one target of every IP code.
"""

import io
import json
import re
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import std_catalog  # noqa: E402
import std_common  # noqa: E402
import std_iec  # noqa: E402
import std_ieee  # noqa: E402
import std_ised  # noqa: E402
import std_refs  # noqa: E402

CFG = std_common.load_config()
IEC = CFG["providers"]["iec"]
IEEE = CFG["providers"]["ieee"]
ISED = CFG["providers"]["ised"]

# ---------------------------------------------------------------------------
# Fictitious pages, laid out like the live pages of 2026-12-10.
# ---------------------------------------------------------------------------

LIFECYCLES = {
    "v1": {"main": {"reference": "IEC 99001:1990", "publication_date": "1990-01-01",
                    "edition": "1.0", "id": "11", "status": "REVISED"}, "versions": []},
    "v2": {"main": {"reference": "IEC 99001:2015+AMD1:2021 CSV", "publication_date": "2021-05-03",
                    "edition": "2.1", "id": "22", "status": "PUBLISHED"},
           "versions": [{"reference": "IEC 99001:2015", "publication_date": "2015-02-01",
                         "edition": "2.0", "id": "21", "status": "PUBLISHED"}]},
}


def iec_page(page_id="22", reference="IEC 99001:2015+AMD1:2021 CSV", with_ref=True):
    """A fictitious IEC webstore product page."""
    ref = ('<div class="reference-number text-primary-dark"><span>%s</span></div>' % reference
           if with_ref else "")
    return """<html><head><title>%s | IEC</title>
<meta property="og:url" content="https://webstore.iec.ch/en/publication/%s" /></head><body>
%s
<div class="publication-title text-lg"><span>Fictitious enclosures - Part 1: Tests</span></div>
<div id="product-description" class="product-description"><div>
Applies to fictitious enclosures rated up to 10 kV. Excludes road vehicles.</div></div>
<table class="iec-table"><tr><td><strong>Publication date</strong></td><td>2021-05-03</td></tr>
<tr><td><strong>Edition</strong></td><td>2.1</td></tr></table>
<table class="iec-table"><tr><td><strong>Stability date</strong></td><td>2030</td></tr>
<tr><td><strong>Pages</strong></td><td>88</td></tr></table>
<script>function initProductLifecycleTab_1() { return {
underDevelopmentProduct: {"reference":"IEC 99001","in_progress":"true","stage":"CD","edition":"3.0","id":"33","forecast_pub_date":"2028-06-30","status":"PREPARING"},
lifecycles: %s,
} }
function initProductRelatedPub_1() {
        return [{"id":21,"reference":"IEC 99001:2015","status":"PUBLISHED","url":"https:\\/\\/webstore.iec.ch\\/en\\/publication\\/21\\/"}]    }
</script></body></html>""" % (reference, page_id, ref, json.dumps(LIFECYCLES))


def ieee_page(status="Active Standard", store_href="https://store.accuristech.com/ieee/products/vendor_id/99999",
              with_designation=True):
    """A fictitious IEEE SA standard page."""
    des = '<h1 id="stnd-designation" class="h5">IEEE 9876-2024</h1>' if with_designation else ""
    return """<html><head><title>IEEE SA - IEEE 9876-2024</title></head><body>
<div class="stnd-status">%s</div>%s
<h2 id="stnd-title">IEEE Standard for Fictitious Arc Measurements</h2>
<a id="stnd-buy-url" class="btn" href="%s">Buy</a>
<div id="stnd-description" class="col-12">This standard defines fictitious arc measurements for
test benches. It does not apply to medium-voltage switchgear.</div>
<dl class="row"><dt class="col-sm-4">Status</dt><dd id="stnd-status">%s</dd>
<dt class="col-sm-4">Superseding</dt><dd id="stnd-superseding"><a id="stnd-superseding-url"
 href="https://standards.ieee.org/ieee/9876/1111">9876-2016</a></dd>
<dt class="col-sm-4">Board Approval</dt><dd id="stnd-approval-date">2024-02-01</dd>
<dt>History</dt><dd><dl class="row"><dt>Published:</dt>
<dd id="stnd-published-date">2024-03-15</dd></dl></dd></dl></body></html>""" % (
        status, des, store_href, status)


ICES_LIST = """<html><head><title>Interference-Causing Equipment Standards</title></head><body>
<details><summary><span class="small" id="ICES001"><strong>ICES-001</strong> Fictitious Heaters</span></summary>
<p class="small"><a href="https://www.ic.gc.ca/eic/site/x.nsf/eng/sf00001.html">ICES-001</a>
sets out limits for fictitious industrial heaters.</p></details>
<details><summary><span class="small" id="ICES009"><strong>ICES-009</strong> Fictitious Digital Apparatus</span></summary>
<p class="small"><a href="https://www.ic.gc.ca/eic/site/x.nsf/eng/sf00009.html">ICES-009</a>
sets out limits for information technology equipment and digital apparatus.</p></details>
</body></html>"""


def ices_page(with_scope=True, with_issue=True):
    """A fictitious ICES page of ISED."""
    issue = '<p class="mrgn-tp-md">Issue\xa04<br />\nMarch 2, 2022<br />Gazette Notice</p>' if with_issue else ""
    scope = """<details><summary><h2 class="h3" id="s1">1. Scope</h2></summary>
<div><p>This section defines the scope of this standard.</p></div></details>
<details><summary><h3 class="h4" id="s1.1">1.1 General</h3></summary>
<div><p>This standard applies to fictitious digital apparatus. Power supplies sold separately fall under ICES-001.</p></div></details>""" if with_scope else ""
    return """<html><head><title>ICES-009 - Fictitious Digital Apparatus</title>
<link rel="canonical" href="https://ised-isde.canada.ca/site/x/en/ices-009" />
<link rel="alternate" hreflang="fr" href="https://ised-isde.canada.ca/site/x/fr/nmb-009" /></head>
<body><h1 id="wb-cont">ICES-009 — Fictitious Digital Apparatus</h1>
<div class="field field--name-body">%s
<details><summary><h2 class="h3" id="sP">Preface</h2></summary><div><p>Interference-Causing
Equipment Standard ICES-009, issue 4, replaces ICES-009, issue 3, dated 2016.</p></div></details>
%s
<details><summary><h2 class="h3" id="s2">2. General requirements</h2></summary>
<div><p>Text that is not the scope.</p></div></details>
</div></body></html>""" % (issue, scope)


# ---------------------------------------------------------------------------
# IEC and IP codes
# ---------------------------------------------------------------------------

class IpCodeTests(unittest.TestCase):
    def test_digits_and_their_meaning(self):
        ip = std_iec.ip_code("IP65", IEC)
        self.assertEqual((ip["standard"], ip["first"], ip["second"]), ("IEC 60529", "6", "5"))
        self.assertIn("dust-tight", ip["first_meaning"])
        self.assertIn("jets", ip["second_meaning"])
        self.assertIsNone(ip["note"])

    def test_x_letters_and_supplementary_letter(self):
        self.assertEqual(std_iec.ip_code("IPX4", IEC)["first_meaning"], "not specified")
        ip = std_iec.ip_code("IP54H", IEC)
        self.assertEqual(ip["supplementary_meaning"], "high-voltage apparatus")
        self.assertIsNotNone(std_iec.ip_code("IP2XC", IEC)["additional_meaning"])

    def test_k_codes_belong_to_iso_20653_and_say_so(self):
        for code in ("IP69K", "IPX9K"):
            ip = std_iec.ip_code(code, IEC)
            self.assertEqual(ip["standard"], "ISO 20653")
            self.assertIn("ISO 20653", ip["note"])
            self.assertIn("IPX9", ip["note"])

    def test_non_codes_are_refused(self):
        for text in ("IP7X", "IPv4", "IP", "IP655", "IPX"):
            self.assertIsNone(std_iec.ip_code(text, IEC), text)

    def test_an_ip_code_points_to_the_known_page_of_iec_60529(self):
        norm = std_iec.normalize("IP67", IEC)
        self.assertEqual(norm["base"], "IEC 60529")
        self.assertEqual(std_iec.product_url(norm, IEC), IEC["known_pages"]["IEC 60529"])

    def test_a_k_code_has_no_page_and_a_hint(self):
        norm = std_iec.normalize("IP69K", IEC)
        self.assertIsNone(std_iec.product_url(norm, IEC))
        self.assertIn("ISO 20653", norm["hint"])


class IecTests(unittest.TestCase):
    def test_spellings_share_one_base(self):
        for text in ("IEC 60529", "CEI 60529", "IEC 60529:1989+AMD1:1999+AMD2:2013 CSV"):
            self.assertEqual(std_iec.normalize(text, IEC)["base"], "IEC 60529", text)
        self.assertEqual(std_iec.normalize("IEC 60529:1989+AMD1:1999+AMD2:2013 CSV", IEC)
                         ["edition_year"], 2013)
        self.assertTrue(std_iec.normalize("CEI 60204-1:2016", IEC)["french"])
        self.assertEqual(std_iec.normalize("IEC/TS 62443-1-1", IEC)["base"], "IEC/TS 62443-1-1")
        self.assertIsNone(std_iec.normalize("ISO 9001:2015", IEC))

    def test_key(self):
        self.assertEqual(std_iec.make_key("iec", 2013, "IEC 60529"), "iec201360529")
        self.assertEqual(std_iec.make_key("iec", None, "IEC/TS 62443-1-1"), "iec0000ts6244311")

    def test_mentions_skip_joint_designations_and_flag_k_codes(self):
        found = std_iec.mentions("Boitier IP65 (IEC 60529), ISO/IEC 27001, IEEE/IEC 62582, "
                                 "lavage IP69K.", IEC)
        self.assertEqual([m["designation"] for m in found], ["IP65", "IEC 60529", "IP69K"])
        self.assertIsNone(found[0]["note"])
        self.assertIn("ISO 20653", found[2]["note"])

    def test_product_page_current_edition(self):
        rec = std_iec.parse_product(iec_page(), "https://webstore.iec.ch/en/publication/22", IEC,
                                    {"ip": std_iec.ip_code("IP65", IEC)})
        self.assertEqual(rec["key"], "iec202199001")
        self.assertEqual((rec["status"], rec["edition"], rec["pages"]), ("current", "2.1", [88]))
        self.assertIn("Excludes road vehicles", rec["preface_scope"])
        self.assertEqual(rec["under_development"]["forecast_pub_date"], "2028-06-30")
        self.assertEqual([h["status"] for h in rec["edition_history"]], ["current", "withdrawn"])
        self.assertEqual(rec["related"][0]["url"], "https://webstore.iec.ch/en/publication/21/")
        self.assertIn("IP65", rec["ip_codes"])

    def test_a_page_of_an_older_edition_is_withdrawn(self):
        rec = std_iec.parse_product(iec_page(page_id="11", reference="IEC 99001:1990"),
                                    "https://webstore.iec.ch/en/publication/11", IEC)
        self.assertEqual(rec["status"], "withdrawn")

    def test_a_version_of_the_newest_edition_is_current(self):
        rec = std_iec.parse_product(iec_page(page_id="21", reference="IEC 99001:2015"),
                                    "https://webstore.iec.ch/en/publication/21", IEC)
        self.assertEqual(rec["status"], "current")

    def test_page_without_reference_is_refused(self):
        with self.assertRaises(std_common.ParseError):
            std_iec.parse_product(iec_page(with_ref=False), "https://webstore.iec.ch/x", IEC)


# ---------------------------------------------------------------------------
# IEEE
# ---------------------------------------------------------------------------

class IeeeTests(unittest.TestCase):
    def test_spellings_share_one_base(self):
        for text in ("IEEE 1584-2018", "IEEE Std 1584-2018", "IEEE 1584"):
            self.assertEqual(std_ieee.normalize(text, IEEE)["base"], "IEEE 1584", text)
        self.assertEqual(std_ieee.normalize("IEEE/ISO/IEC 26531-2023", IEEE)["edition_year"], 2023)
        self.assertIsNone(std_ieee.normalize("IEEE Transactions", IEEE))

    def test_mentions_skip_a_conference_year(self):
        found = std_ieee.mentions("Proc. IEEE 2019 Int. Conf.; IEEE Std 2030; IEEE 2030-2011; "
                                  "IEEE 802.3.", IEEE)
        self.assertEqual([m["designation"] for m in found],
                         ["IEEE Std 2030", "IEEE 2030-2011", "IEEE 802.3"])

    def test_ordinary_engineering_text_is_not_a_standard(self):
        # Review round 2, finding 1: a word that starts with IEEE and a number is not a
        # designation. These strings were read as IEEE 14, IEEE 12T and IEEE 14B.
        for text in ("the IEEE 14-bus test system", "the IEEE 12th Conference",
                     "the IEEE 123-node feeder", "the IEEE 14bus case"):
            self.assertEqual(std_ieee.mentions(text, IEEE), [], text)

    def test_a_two_letter_amendment_suffix_is_kept_whole(self):
        # IEEE 802.3at and 802.11ac are amendments; the suffix was cut to one letter.
        found = std_ieee.mentions("PoE as in IEEE 802.3at and IEEE 802.11ac.", IEEE)
        self.assertEqual([m["base"] for m in found], ["IEEE 802.3AT", "IEEE 802.11AC"])
        self.assertEqual(std_ieee.normalize("IEEE 802.3at", IEEE)["base"], "IEEE 802.3AT")

    def test_product_page(self):
        rec = std_ieee.parse_product(ieee_page(), "https://standards.ieee.org/ieee/9876/2222/", IEEE)
        self.assertEqual(rec["key"], "ieeestd20249876")
        self.assertEqual(rec["status"], "current")
        self.assertIn("medium-voltage", rec["preface_scope"])
        self.assertEqual(rec["cite_url"], "https://store.accuristech.com/ieee/products/vendor_id/99999")
        self.assertEqual(rec["related"][0]["designation"], "IEEE 9876-2016")
        self.assertEqual(rec["related"][0]["status"], "withdrawn")
        self.assertNotIn("doi", rec)

    def test_inactive_is_withdrawn_although_it_contains_active(self):
        rec = std_ieee.parse_product(ieee_page(status="Inactive-Withdrawn Standard"),
                                     "https://standards.ieee.org/ieee/9876/2222/", IEEE)
        self.assertEqual(rec["status"], "withdrawn")

    def test_store_link_on_another_host_is_not_the_citation(self):
        rec = std_ieee.parse_product(ieee_page(store_href="https://shop.example.org/x"),
                                     "https://standards.ieee.org/ieee/9876/2222/", IEEE)
        self.assertIsNone(rec["store_url"])
        self.assertEqual(rec["cite_url"], "https://standards.ieee.org/ieee/9876/2222/")

    def test_page_without_designation_is_refused(self):
        with self.assertRaises(std_common.ParseError):
            std_ieee.parse_product(ieee_page(with_designation=False), "https://standards.ieee.org/x", IEEE)

    def test_a_project_page_is_refused_however_it_is_headed(self):
        # Both headings were measured on 2026-12-10 ('IEEE P1584', 'P1701'), with the
        # status 'Active PAR', which would otherwise read as current.
        for heading in ("IEEE P9876", "P9876"):
            page = ieee_page(status="Active PAR").replace(">IEEE 9876-2024</h1>", ">%s</h1>" % heading)
            with self.assertRaisesRegex(std_common.ParseError, "project"):
                std_ieee.parse_product(page, "https://standards.ieee.org/ieee/9876/3333/", IEEE)

    def test_a_project_cited_in_a_report_carries_a_note_and_has_no_page(self):
        found = std_ieee.mentions("Le projet IEEE P1584 est en cours.", IEEE)
        self.assertIn("project", found[0]["note"])
        self.assertIsNone(std_ieee.product_url(std_ieee.normalize("IEEE P1584", IEEE), IEEE))
        self.assertIsNone(std_ieee.mentions("Selon IEEE C37.2-2022.", IEEE)[0].get("note"))


# ---------------------------------------------------------------------------
# ISED ICES
# ---------------------------------------------------------------------------

class IsedTests(unittest.TestCase):
    def test_english_and_french_names_share_one_base(self):
        a = std_ised.normalize("ICES-003", ISED)
        b = std_ised.normalize("NMB-003, édition 7", ISED)
        self.assertEqual((a["base"], b["base"], b["french"], b["issue"]), ("ICES-003", "ICES-003", True, 7))
        self.assertEqual(std_ised.normalize("ICES-Gen", ISED)["base"], "ICES-GEN")
        self.assertIsNone(std_ised.normalize("ICES 003", ISED))

    def test_list_page_and_filter(self):
        cards = std_ised.parse_search(ICES_LIST, "https://ised-isde.canada.ca/list", ISED)
        self.assertEqual([c["base"] for c in cards], ["ICES-001", "ICES-009"])
        self.assertEqual([c["base"] for c in std_ised.filter_cards(cards, "NMB-009", ISED)], ["ICES-009"])
        self.assertEqual([c["base"] for c in std_ised.filter_cards(cards, "digital apparatus", ISED)],
                         ["ICES-009"])
        self.assertEqual(std_ised.filter_cards(cards, "submarine cables", ISED), [])

    def test_product_page(self):
        rec = std_ised.parse_product(ices_page(), "https://www.ic.gc.ca/x", ISED)
        self.assertEqual((rec["key"], rec["issue"], rec["date"]), ("ised2022ices009", 4, "2022-03-02"))
        self.assertEqual(rec["designation"], "ICES-009 Issue 4")
        self.assertEqual(rec["title"], "Fictitious Digital Apparatus")
        self.assertIn("1.1 General", rec["preface_scope"])
        self.assertNotIn("not the scope", rec["preface_scope"])
        self.assertEqual(rec["url"], "https://ised-isde.canada.ca/site/x/en/ices-009")
        self.assertEqual(rec["designation_fr"], "NMB-009")
        self.assertEqual(rec["edition_history"][1]["designation"], "ICES-009 Issue 3")
        self.assertEqual(rec["edition_history"][1]["status"], "withdrawn")
        self.assertEqual([r["designation"] for r in rec["related"]], ["ICES-001"])

    def test_page_without_scope_or_issue_is_refused(self):
        for page in (ices_page(with_scope=False), ices_page(with_issue=False)):
            with self.assertRaises(std_common.ParseError):
                std_ised.parse_product(page, "https://www.ic.gc.ca/x", ISED)


# ---------------------------------------------------------------------------
# Configuration and the plain HTTP attempt
# ---------------------------------------------------------------------------

class ConfigTests(unittest.TestCase):
    def test_new_providers_satisfy_their_adapter(self):
        for name, adapter in (("iec", std_iec), ("ieee", std_ieee), ("ised", std_ised)):
            std_common.check_adapter_keys(adapter, CFG["providers"][name], name)

    def test_user_agent_names_no_one(self):
        ua = CFG["http_user_agent"]
        for forbidden in ("://", "@", "github", "uqac", "mozilla"):
            self.assertNotIn(forbidden, ua.lower())

    def test_the_ieee_store_is_never_a_host_to_read(self):
        self.assertNotIn(IEEE["store_host"], std_catalog.allowed_hosts(IEEE))

    def test_no_citation_key_looks_like_a_student_permanent_code(self):
        # The machine-wide privacy guard refuses a word of 4 letters and 8 digits
        # (a Quebec student permanent code) in every commit. Measured 2026-12-10:
        # the first IEEE key scheme (ieee, year, number) matched it, so a report
        # citing an IEEE standard could never be committed. The rule is read from
        # the repository's own rules file rather than restated here.
        import tomllib
        rules = HERE.parents[4] / ".claude" / "hooks" / "git" / "privacy-rules.toml"
        doc = tomllib.loads(rules.read_text(encoding="utf-8"))
        rule = next(r for r in doc["rules"] if r["id"] == "quebec-code-permanent")
        pattern = re.compile(rule["regex"])
        import std_csa
        import std_legisquebec
        csa = CFG["providers"]["csa"]
        law = CFG["providers"]["legisquebec"]
        keys = [std_ieee.make_key(IEEE["key_prefix"], 2018, "IEEE 1584"),
                std_ieee.make_key(IEEE["key_prefix"], 2022, "IEEE 802.3"),
                std_ieee.make_key(IEEE["key_prefix"], 2022, "IEEE C37.2"),
                std_ieee.make_key(IEEE["key_prefix"], 2011, "IEEE 2030"),
                std_iec.make_key(IEC["key_prefix"], 2013, "IEC 60529"),
                std_iec.make_key(IEC["key_prefix"], 2025, "IEC 61131-3"),
                std_ised.make_key(ISED["key_prefix"], 2020, "ICES-003"),
                std_csa.make_key(csa["key_prefix"], 2023, "Z432"),
                std_legisquebec.make_key("P-39.1", law)]
        for key in keys:
            self.assertIsNone(pattern.search(key), key)
        # Negative control: the retired scheme is refused, so the check can fail.
        self.assertIsNotNone(pattern.search("ieee" + "2018" + "1584"))

    def test_host_check_uses_allowed_hosts(self):
        std_catalog._check_host("https://www.ic.gc.ca/eic/x.html", ISED)
        with self.assertRaises(std_catalog.RefusalError):
            std_catalog._check_host("https://www.ic.gc.ca/eic/x.html", CFG["providers"]["csa"])
        with self.assertRaises(std_catalog.RefusalError):
            std_catalog._check_host("http://ised-isde.canada.ca/x", ISED)


def _no_launch(*_):
    raise AssertionError("the browser must not start")


class _Recorder:
    """A fake HTTP getter answering from a URL -> page map, or raising."""

    def __init__(self, pages=None, error=None):
        self.pages, self.error, self.calls = pages or {}, error, []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error is not None:
            raise self.error
        return self.pages[url], url


class HttpAttemptTests(unittest.TestCase):
    def test_plain_request_first_and_no_browser(self):
        url = "https://webstore.iec.ch/en/publication/22"
        getter = _Recorder({url: iec_page()})
        br = std_catalog.Browser(CFG, launcher=_no_launch, http_getter=getter, sleep=lambda s: None)
        html, attempt = br.get(url, IEC["expected_markers"]["product"], IEC)
        self.assertEqual(attempt, "http")
        kwargs = getter.calls[0][1]
        self.assertEqual(kwargs["user_agent"], CFG["http_user_agent"])
        self.assertEqual(kwargs["hosts"], {"webstore.iec.ch"})

    def test_a_refusal_goes_to_the_browser_and_is_not_retried(self):
        getter = _Recorder(error=std_catalog.HttpBlocked("HTTP 403"))
        launched = []

        class Ctx:
            pages = []

            def new_page(self):
                return Page()

            def close(self):
                pass

        class Page:
            def goto(self, url, timeout, wait_until):
                self.url = url

            def title(self):
                return "ok"

            def content(self):
                return iec_page()

        def launch(headed, fresh):
            launched.append((headed, fresh))
            return Ctx()

        br = std_catalog.Browser(CFG, launcher=launch, http_getter=getter, sleep=lambda s: None)
        _, attempt = br.get("https://webstore.iec.ch/a", "reference-number", IEC)
        self.assertEqual(attempt, CFG["attempts"][0]["name"])
        br.get("https://webstore.iec.ch/b", "reference-number", IEC)
        self.assertEqual(len(getter.calls), 1)  # blocked once: never asked again this run

    def test_a_page_without_marker_is_not_a_block(self):
        url = "https://webstore.iec.ch/a"
        getter = _Recorder({url: "<html><title>Other</title></html>"})
        br = std_catalog.Browser(CFG, launcher=_no_launch, http_getter=getter, sleep=lambda s: None)
        # Falls through to the browser, whose launch fails here: every attempt fails.
        with self.assertRaises(std_catalog.CatalogError):
            br.get(url, "reference-number", IEC)
        self.assertFalse(br._http_blocked)

    def test_a_block_page_title_counts_as_a_refusal(self):
        url = "https://webstore.iec.ch/a"
        getter = _Recorder({url: "<html><head><title>Just a moment...</title></head>reference-number</html>"})
        br = std_catalog.Browser(CFG, launcher=_no_launch, http_getter=getter, sleep=lambda s: None)
        with self.assertRaises(std_catalog.CatalogError):
            br.get(url, "reference-number", IEC)
        self.assertTrue(br._http_blocked)

    def test_provider_delay_between_pages(self):
        pages = {"https://ised-isde.canada.ca/a": "field--name-body",
                 "https://ised-isde.canada.ca/b": "field--name-body"}
        slept = []
        br = std_catalog.Browser(CFG, launcher=_no_launch, http_getter=_Recorder(pages),
                                 sleep=slept.append)
        br.get("https://ised-isde.canada.ca/a", "field--name-body", ISED)
        br.get("https://ised-isde.canada.ca/b", "field--name-body", ISED)
        self.assertEqual(slept, [ISED["page_delay_s"]])


class _Resp:
    """A fake urllib response."""

    def __init__(self, body, final, charset="utf-8"):
        self.body, self.final = body, final
        self.headers = mock.Mock()
        self.headers.get_content_charset.return_value = charset

    def read(self, n):
        return self.body[:n]

    def geturl(self):
        return self.final

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class HttpGetTests(unittest.TestCase):
    KW = {"hosts": {"webstore.iec.ch"}, "user_agent": "x/1", "timeout": 5, "max_bytes": 100}

    def _opener(self, resp=None, error=None):
        opener = mock.Mock()
        if error is not None:
            opener.open.side_effect = error
        else:
            opener.open.return_value = resp
        return mock.patch.object(std_catalog.urllib.request, "build_opener", return_value=opener)

    def test_reads_and_decodes(self):
        with self._opener(_Resp("é".encode("utf-8"), "https://webstore.iec.ch/a")):
            text, final = std_catalog.http_get("https://webstore.iec.ch/a", **self.KW)
        self.assertEqual((text, final), ("é", "https://webstore.iec.ch/a"))

    def test_status_403_is_a_block(self):
        err = urllib.error.HTTPError("https://webstore.iec.ch/a", 403, "Forbidden", {}, None)
        with self._opener(error=err), self.assertRaises(std_catalog.HttpBlocked):
            std_catalog.http_get("https://webstore.iec.ch/a", **self.KW)

    def test_too_large_and_foreign_final_host_are_failures(self):
        with self._opener(_Resp(b"x" * 101, "https://webstore.iec.ch/a")), \
                self.assertRaises(std_catalog.CatalogError):
            std_catalog.http_get("https://webstore.iec.ch/a", **self.KW)
        with self._opener(_Resp(b"ok", "https://evil.example.org/a")), \
                self.assertRaises(std_catalog.CatalogError):
            std_catalog.http_get("https://webstore.iec.ch/a", **self.KW)

    def test_redirect_guard(self):
        guard = std_catalog._RedirectGuard({"webstore.iec.ch"})
        req = urllib.request.Request("https://webstore.iec.ch/a")
        self.assertIsNotNone(guard.redirect_request(req, None, 302, "Found", {},
                                                    "https://webstore.iec.ch/b"))
        for bad in ("https://evil.example.org/b", "http://webstore.iec.ch/b"):
            with self.assertRaises(urllib.error.HTTPError):
                guard.redirect_request(req, None, 302, "Found", {}, bad)


# ---------------------------------------------------------------------------
# fetch, save and the reference tools
# ---------------------------------------------------------------------------

class _PageBrowser:
    """A fake browser answering from a URL -> page map."""

    def __init__(self, pages):
        self.pages, self.urls, self.level, self.cfg = pages, [], 0, CFG

    def get(self, url, marker, pcfg=None):
        self.urls.append(url)
        return self.pages[url], "http"


class FetchTests(unittest.TestCase):
    def test_ip_code_fetches_iec_60529_and_keeps_the_code(self):
        url = IEC["known_pages"]["IEC 60529"]
        br = _PageBrowser({url: iec_page()})
        rec = std_catalog.fetch_record(br, std_iec, IEC, "IP65", "fr", CFG)
        self.assertEqual(br.urls, [url])
        self.assertIn("IP65", rec["ip_codes"])

    def test_k_code_and_unknown_page_are_refusals_with_a_reason(self):
        br = _PageBrowser({})
        with self.assertRaisesRegex(std_catalog.RefusalError, "ISO 20653"):
            std_catalog.fetch_record(br, std_iec, IEC, "IP69K", "fr", CFG)
        with self.assertRaisesRegex(std_catalog.RefusalError, "web search"):
            std_catalog.fetch_record(br, std_iec, IEC, "IEC 61131-3", "fr", CFG)
        with self.assertRaisesRegex(std_catalog.RefusalError, "cannot be guessed"):
            std_catalog.fetch_record(br, std_ieee, IEEE, "IEEE 1584-2018", "fr", CFG)
        self.assertEqual(br.urls, [])

    def test_ices_through_the_list_page(self):
        list_url = ISED["catalogue_base"] + ISED["search_path"]
        br = _PageBrowser({list_url: ICES_LIST,
                           "https://www.ic.gc.ca/eic/site/x.nsf/eng/sf00009.html": ices_page()})
        rec = std_catalog.fetch_record(br, std_ised, ISED, "NMB-009", "fr", CFG)
        self.assertEqual(rec["key"], "ised2022ices009")

    def test_save_keeps_the_ip_codes_of_earlier_runs(self):
        with tempfile.TemporaryDirectory() as out:
            for code in ("IP65", "IP67"):
                rec = std_iec.parse_product(iec_page(), "https://webstore.iec.ch/en/publication/22",
                                            IEC, {"ip": std_iec.ip_code(code, IEC)})
                std_catalog.save(rec, out, "2026-12-10", dry_run=False)
            saved = json.loads((Path(out) / "iec202199001.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(saved["ip_codes"]), ["IP65", "IP67"])


class RefsTests(unittest.TestCase):
    def _records(self):
        iec = std_iec.parse_product(iec_page(), "https://webstore.iec.ch/en/publication/22", IEC)
        iec["base"] = "IEC 60529"  # stand in for IEC 60529 so the IP mentions find it
        ieee = std_ieee.parse_product(ieee_page(), "https://standards.ieee.org/ieee/9876/2222/", IEEE)
        ices = std_ised.parse_product(ices_page(), "https://www.ic.gc.ca/x", ISED)
        out = {}
        for rec in (iec, ieee, ices):
            rec.update(retrieved="2026-12-10", attempt="http")
            out[rec["key"]] = rec
        return out

    def test_bib_cites_the_ieee_store_link(self):
        recs = self._records()
        verdicts = {"language": "fr", "standards": [
            {"key": "ieeestd20249876", "verdict": "required", "justification": "x" * 50}]}
        bib = std_refs.bib_entries(recs, verdicts, CFG)
        self.assertIn("url = {https://store.accuristech.com/ieee/products/vendor_id/99999}", bib)
        self.assertNotIn("doi", bib)

    def test_check_reads_ip_codes_and_ices_issues(self):
        tex = ("Le boitier IP65 resiste aux jets.\n"
               "Le lavage IP69K est prevu.\n"
               "Les emissions suivent ICES-009 Issue 3.\n")
        out = std_refs.check(tex, self._records(), None, CFG)
        ip65 = next(m for m in out["mentions"] if m["written"] == "IP65")
        self.assertEqual(ip65["key"], "iec202199001")
        self.assertIn("jets", ip65["ip"]["second_meaning"])
        kinds = {(f["kind"], f.get("written")) for f in out["findings"]}
        self.assertIn(("not_fetched", "IP69K"), kinds)
        self.assertIn(("withdrawn_edition", "ICES-009 Issue 3"), kinds)
        k_finding = next(f for f in out["findings"] if f.get("written") == "IP69K")
        self.assertIn("ISO 20653", k_finding["note"])

    def test_current_ices_issue_is_not_flagged(self):
        out = std_refs.check("Selon ICES-009 Issue 4.\n", self._records(), None, CFG)
        self.assertEqual(out["findings"], [])


class CliTests(unittest.TestCase):
    def test_fetch_of_a_k_code_is_a_refusal_exit_2(self):
        with tempfile.TemporaryDirectory() as out:
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = std_catalog.main(["--provider", "iec", "fetch", "IP69K", "--out-dir", out])
            self.assertEqual(code, 2)
            self.assertIn("ISO 20653", json.loads(buf.getvalue())["refused"])
            self.assertEqual(list(Path(out).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
