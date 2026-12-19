# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-10

"""
Offline tests of the Quebec legislation adapter (std_legisquebec) and of its use by
std_catalog and std_refs: citations, keys, the consolidated law page, the annual act text,
the pdf command (download and reader injected) and the law rows of the BibTeX, the tables
and the report check. Fictitious laws only (R34), no network, no browser.
"""

import io
import json
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import std_catalog  # noqa: E402
import std_common  # noqa: E402
import std_legisquebec as lq  # noqa: E402
import std_refs  # noqa: E402

FIX = HERE / "fixtures"
CFG = std_common.load_config()
P = CFG["providers"]["legisquebec"]
LAW_URL = "https://www.legisquebec.gouv.qc.ca/fr/document/lc/X-99.9"
PDF_URL = "https://www.publicationsduquebec.gouv.qc.ca/fileadmin/x/2099C9F.PDF"
LAW_HTML = (FIX / "law_fr.html").read_text(encoding="utf-8")

# Fictitious first pages of an annual act, laid out like the real LQ 2021, c. 25 PDF.
ANNUAL_TEXT = """PREMIÈRE SESSION
Projet de loi no 999
(2099, chapitre 9)
Loi fictive modernisant
l’encadrement des capteurs
Présenté le 1 juin 2098
Sanctionné le 22 septembre 2099
Éditeur officiel du Québec
NOTES EXPLICATIVES
Cette loi fictive modernise l’encadrement des capteurs d’atelier.
Elle introduit une évaluation des risques.
LOIS MODIFIÉES PAR CETTE LOI :
−  Loi fictive sur la protection des capteurs d’atelier
(chapitre X-99.9);
−  Code fictif des ateliers (chapitre Y-1.001).
LE PARLEMENT DU QUÉBEC DÉCRÈTE CE QUI SUIT :
1. Texte fictif.
"""


class CitationTests(unittest.TestCase):
    def test_common_names_resolve_through_the_aliases(self):
        self.assertEqual(lq.normalize("Loi 25", P)["base"], "LQ 2021, c. 25")
        self.assertEqual(lq.normalize("Code civil du Québec", P)["base"], "CCQ-1991")

    def test_citation_forms(self):
        for text, base, kind in (("RLRQ, c. P-39.1", "P-39.1", "consolidated"),
                                 ("chapitre P-39.1", "P-39.1", "consolidated"),
                                 ("RLRQ c A-2.1", "A-2.1", "consolidated"),  # McGill 9e, no dot
                                 ("LQ 2021, c 25", "LQ 2021, c. 25", "annual"),
                                 ("C.c.Q.", "CCQ-1991", "consolidated"),
                                 ("LQ 2021, c. 25", "LQ 2021, c. 25", "annual"),
                                 ("L.Q. 2021, ch. 25", "LQ 2021, c. 25", "annual")):
            n = lq.normalize(text, P)
            self.assertEqual((n["base"], n["kind"]), (base, kind), text)
            self.assertIsNone(n["edition_year"])
        self.assertIsNone(lq.normalize("Protection des machines", P))

    def test_keys_and_written_citation(self):
        self.assertEqual(lq.make_key("P-39.1", P), "rlrqp391")
        self.assertEqual(lq.make_key("CCQ-1991", P), "ccq1991")
        self.assertEqual(lq.make_key("LQ 2021, c. 25", P), "lq2021c25")
        self.assertEqual(lq.designation_for("P-39.1", P), "RLRQ, c. P-39.1")
        self.assertEqual(lq.designation_for("LQ 2021, c. 25", P), "LQ 2021, c. 25")

    def test_page_url_for_a_consolidated_law_only(self):
        self.assertTrue(lq.product_url(lq.normalize("RLRQ, c. P-39.1", P), P).endswith("/lc/P-39.1"))
        self.assertTrue(lq.product_url(lq.normalize("C.c.Q.", P), P).endswith("/lc/ccq-1991"))
        self.assertIsNone(lq.product_url(lq.normalize("Loi 25", P), P))

    def test_mentions_in_a_sentence_without_double_counting(self):
        found = lq.mentions("La Loi 25 (LQ 2021, c. 25) modifie la loi RLRQ, c. P-39.1 et "
                            "touche l’article 35 C.c.Q.", P)
        self.assertEqual([m["base"] for m in found],
                         ["LQ 2021, c. 25", "LQ 2021, c. 25", "P-39.1", "CCQ-1991"])


class ConsolidatedPageTests(unittest.TestCase):
    def test_identification_and_date(self):
        r = lq.parse_product(LAW_HTML, LAW_URL, P)
        self.assertEqual((r["key"], r["designation"], r["kind"]), ("rlrqx999", "RLRQ, c. X-99.9", "law"))
        self.assertEqual(r["title"], "Loi fictive sur la protection des capteurs d'atelier")
        self.assertEqual((r["consolidated_to"], r["year"]), ("2026-03-01", 2026))

    def test_scope_is_article_one_with_its_exclusion(self):
        r = lq.parse_product(LAW_HTML, LAW_URL, P)
        self.assertIn("capteurs fictifs installés en atelier", r["preface_scope"])
        self.assertIn("ne s’applique pas aux capteurs domestiques", r["preface_scope"])
        self.assertNotIn("2001, c. 10", r["preface_scope"])  # the history note is not scope

    def test_amending_acts_counted_and_hidden_duplicates_dropped(self):
        r = lq.parse_product(LAW_HTML, LAW_URL, P)
        acts = {x["designation"]: x["articles"] for x in r["related"]}
        self.assertEqual(acts["LQ 2021, c. 25"], ["3.3", "8.1"])
        self.assertEqual(acts["LQ 2001, c. 10"], ["1", "40"])
        self.assertIsNone(r["related"][0]["url"])  # an amending act has no page to follow

    def test_articles_of_an_amending_act_and_by_number(self):
        r = lq.parse_product(LAW_HTML, LAW_URL, P, {"amending": "Loi 25", "articles": ["40"]})
        self.assertEqual(sorted(r["articles"]), ["3.3", "40", "8.1"])
        self.assertEqual(r["articles"]["8.1"]["history"], "2021, c. 25, a. 107; 2023, c. 4, a. 2.")
        self.assertIn("localise un employé", r["articles"]["8.1"]["text"])
        self.assertEqual(r["amending_asked"], "LQ 2021, c. 25")

    def test_article_range(self):
        r = lq.parse_product(LAW_HTML, LAW_URL, P, {"articles": ["1-8"]})
        self.assertEqual(sorted(r["articles"]), ["1", "3.3"])

    def test_no_article_kept_unless_asked(self):
        self.assertEqual(lq.parse_product(LAW_HTML, LAW_URL, P)["articles"], {})

    def test_page_without_identification_is_refused(self):
        with self.assertRaises(std_common.ParseError):
            lq.parse_product("<html><title>403</title></html>", LAW_URL, P)


class AnnualActTests(unittest.TestCase):
    def test_title_assent_notes_and_amended_laws(self):
        r = lq.parse_annual_text(ANNUAL_TEXT, PDF_URL, P, "LQ 2099, c. 9")
        self.assertEqual((r["key"], r["designation"], r["law_kind"]), ("lq2099c9", "LQ 2099, c. 9", "annual"))
        self.assertEqual(r["title"], "Loi fictive modernisant l’encadrement des capteurs")
        self.assertEqual(r["assented"], "2099-09-22")
        self.assertIn("évaluation des risques", r["preface_scope"])
        self.assertNotIn("LOIS MODIFIÉES", r["preface_scope"])
        self.assertEqual([x["designation"] for x in r["related"]], ["RLRQ, c. X-99.9", "RLRQ, c. Y-1.001"])
        self.assertTrue(r["related"][0]["url"].endswith("/lc/X-99.9"))

    def test_refusals(self):
        with self.assertRaises(std_common.ParseError):
            lq.parse_annual_text(ANNUAL_TEXT, PDF_URL, P, "RLRQ, c. P-39.1")
        with self.assertRaises(std_common.ParseError):
            lq.parse_annual_text("Page d'erreur", PDF_URL, P, "LQ 2099, c. 9")
        with self.assertRaises(std_common.ParseError):
            lq.parse_search("", "", P)


class _OnePageBrowser:
    """Fake Browser: returns one page and records the URLs asked."""

    def __init__(self, html):
        self.html, self.urls, self.level, self.cfg = html, [], 0, CFG

    def get(self, url, marker, pcfg=None):
        self.urls.append(url)
        return self.html, "background"


class CatalogLawTests(unittest.TestCase):
    def test_fetch_builds_the_url_without_a_search(self):
        br = _OnePageBrowser(LAW_HTML)
        rec = std_catalog.fetch_record(br, lq, P, "RLRQ, c. X-99.9", "fr", CFG,
                                       {"articles": ["8.1"]})
        self.assertEqual(br.urls, [LAW_URL])
        self.assertEqual(list(rec["articles"]), ["8.1"])

    def test_annual_act_and_search_are_refusals(self):
        with self.assertRaises(std_catalog.RefusalError):
            std_catalog.fetch_record(_OnePageBrowser(""), lq, P, "Loi 25", "fr", CFG)
        with self.assertRaises(std_catalog.RefusalError):
            std_catalog.search(_OnePageBrowser(""), lq, P, "renseignements", 5)

    def test_pdf_host_scheme_and_citation_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            for url in ("https://evil.example.org/x.pdf", PDF_URL.replace("https", "http")):
                with self.assertRaises(std_catalog.RefusalError):
                    std_catalog.fetch_annual_pdf(lq, P, url, "LQ 2099, c. 9", tmp, "2026-12-10", False)
            with self.assertRaises(std_catalog.RefusalError):
                std_catalog.fetch_annual_pdf(lq, P, PDF_URL, "RLRQ, c. P-39.1", tmp, "2026-12-10", False)

    def test_pdf_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            rec, path = std_catalog.fetch_annual_pdf(
                lq, P, PDF_URL, "LQ 2099, c. 9", tmp, "2026-12-10", True,
                downloader=lambda u, d: self.fail("no download on a dry run"))
            self.assertIsNone(rec)
            self.assertTrue(path.endswith("lq2099c9.pdf"))
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_pdf_writes_the_file_and_its_record(self):
        def downloader(url, dest):
            Path(dest).write_bytes(b"%PDF-1.7 fictitious")
            return dest

        with tempfile.TemporaryDirectory() as tmp:
            rec, path = std_catalog.fetch_annual_pdf(
                lq, P, PDF_URL, "LQ 2099, c. 9", tmp, "2026-12-10", False,
                downloader=downloader, reader=lambda p, n: ANNUAL_TEXT)
            saved = json.loads((Path(tmp) / "lq2099c9.json").read_text(encoding="utf-8"))
            self.assertEqual((saved["pdf"], saved["attempt"], saved["retrieved"]),
                             ("lq2099c9.pdf", "http", "2026-12-10"))
            self.assertEqual(len(saved["sha256"]), 64)

    def test_refused_download_is_a_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(std_catalog.CatalogError):
                std_catalog.fetch_annual_pdf(lq, P, PDF_URL, "LQ 2099, c. 9", tmp, "2026-12-10",
                                             False, downloader=lambda u, d: None,
                                             reader=lambda p, n: ANNUAL_TEXT)

    def test_article_ranges_compare_numbers_part_by_part(self):
        # Review round 2, finding 3: 2.10 was read as 2.1 (float), so it fell outside
        # 2.2-2.20 and a range ending at 8.9 wrongly held 8.10's neighbour 8.1.
        self.assertTrue(lq._in_ranges("2.10", ["2.2-2.20"]))
        self.assertFalse(lq._in_ranges("8.10", ["8.2-8.9"]))
        self.assertFalse(lq._in_ranges("2.1", ["2.2-2.20"]))
        self.assertTrue(lq._in_ranges("40", ["35-41"]))
        self.assertTrue(lq._in_ranges("3.3", ["3.3"]))
        self.assertFalse(lq._in_ranges("12", ["2.2-abc"]))  # a malformed range matches nothing

    # Review round 1, finding 2: the pdf_hosts check ran on the first URL only, and the
    # default downloader never looked at the host of a redirect hop.
    def test_default_download_guards_every_redirect_hop(self):
        seen = {}

        class _Opener:
            def open(self, request, timeout):
                raise urllib.error.HTTPError(request.full_url, 302, "refused", {}, None)

        def fake_build_opener(*handlers):
            seen["handlers"] = handlers
            return _Opener()

        with tempfile.TemporaryDirectory() as tmp:
            dest = str(Path(tmp) / "a.pdf")
            with mock.patch.object(std_catalog.urllib.request, "build_opener", fake_build_opener):
                self.assertIsNone(std_catalog.download_pdf(
                    PDF_URL, dest, set(P["pdf_hosts"]), max_bytes=1000, timeout=5))
            self.assertFalse(Path(dest).exists())
        guards = [h for h in seen["handlers"] if isinstance(h, std_catalog._RedirectGuard)]
        self.assertEqual([g.hosts for g in guards], [set(P["pdf_hosts"])])

    def test_redirect_to_a_foreign_host_is_refused_by_the_guard(self):
        guard = std_catalog._RedirectGuard(set(P["pdf_hosts"]))
        req = std_catalog.urllib.request.Request(PDF_URL)
        with self.assertRaises(std_catalog.urllib.error.HTTPError):
            guard.redirect_request(req, None, 302, "Found", {}, "https://evil.example.org/x.pdf")

    def test_download_pdf_validates_the_body(self):
        class _Resp:
            def __init__(self, body, final=PDF_URL):
                self.body, self.final = body, final

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, n):
                return self.body[:n]

            def geturl(self):
                return self.final

        class _Opener:
            def __init__(self, resp):
                self.resp = resp

            def open(self, request, timeout):
                return self.resp

        hosts = set(P["pdf_hosts"])
        with tempfile.TemporaryDirectory() as tmp:
            dest = str(Path(tmp) / "a.pdf")
            ok = std_catalog.download_pdf(PDF_URL, dest, hosts, max_bytes=1000, timeout=5,
                                          opener=_Opener(_Resp(b"%PDF-1.7 fictitious")))
            self.assertEqual(ok, dest)
            self.assertEqual(Path(dest).read_bytes(), b"%PDF-1.7 fictitious")
            bad = {"not a pdf": _Resp(b"<html>erreur</html>"),
                   "too large": _Resp(b"%PDF-1.7" + b"x" * 2000),
                   "foreign final host": _Resp(b"%PDF-1.7 x", "https://evil.example.org/x.pdf")}
            for label, resp in bad.items():
                other = str(Path(tmp) / (label.replace(" ", "_") + ".pdf"))
                self.assertIsNone(std_catalog.download_pdf(PDF_URL, other, hosts, max_bytes=1000,
                                                           timeout=5, opener=_Opener(resp)),
                                  label)
                self.assertFalse(Path(other).exists(), label)
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["a.pdf"])

    def test_ingest_cli_keeps_the_amended_articles(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp) / "page.html"
            saved.write_text(json.dumps(LAW_HTML), encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = std_catalog.main(["--provider", "legisquebec", "ingest", str(saved),
                                         "--url", LAW_URL, "--out-dir", tmp, "--date",
                                         "2026-12-10", "--amending", "LQ 2021, c. 25"])
            rep = json.loads(buf.getvalue())
            self.assertEqual(code, 0)
            self.assertEqual(rep["record"]["articles_kept"], ["3.3", "8.1"])


class RefsLawTests(unittest.TestCase):
    def setUp(self):
        law = lq.parse_product(LAW_HTML, LAW_URL, P, {"amending": "Loi 25"})
        law["retrieved"], law["attempt"] = "2026-12-10", "manual"
        act = lq.parse_annual_text(ANNUAL_TEXT, PDF_URL, P, "LQ 2099, c. 9")
        act["retrieved"], act["attempt"] = "2026-12-10", "http"
        self.records = {law["key"]: law, act["key"]: act}
        self.verdicts = {"language": "fr", "standards": [
            {"key": "rlrqx999", "verdict": "required",
             "justification": "L’art. 8.1 vise la localisation d’un employé par un capteur, ce que fait le projet."},
            {"key": "lq2099c9", "verdict": "not_required",
             "justification": "Loi modificatrice : ses règles s’appliquent par la loi refondue X-99.9 citée."}]}

    def test_records_and_verdicts_validate(self):
        self.assertEqual(std_refs.validate(self.records, self.verdicts, CFG), [])

    def test_bib_entries_use_the_legal_citation(self):
        bib = std_refs.bib_entries(self.records, self.verdicts, CFG)
        self.assertIn("@misc{rlrqx999,", bib)
        self.assertIn("howpublished = {RLRQ, c. X-99.9}", bib)
        self.assertIn("À jour au 2026-03-01", bib)
        self.assertIn("howpublished = {LQ 2099, c. 9}", bib)
        self.assertIn("Sanctionnée le 2099-09-22", bib)
        self.assertNotIn("@techreport", bib)

    def test_law_tables_are_apart_from_the_standards(self):
        tex = std_refs.render(self.records, self.verdicts, CFG)
        self.assertIn(r"\label{tab:lois-applicables-projet}", tex)
        self.assertIn(r"\label{tab:lois-exclues-projet}", tex)
        self.assertNotIn("tab:normes-requises-projet", tex)
        self.assertIn(r"\textbf{Loi}", tex)

    def test_report_check_finds_law_mentions_and_keys(self):
        tex = ("Le projet localise les employés (art. 8.1, RLRQ, c. X-99.9) \\cite{rlrqx999}.\n"
               "La LQ 2099, c. 9 a modifié cette loi \\cite{lq2099c9, otis2024diagnosis}.\n"
               "La Loi 25 est aussi citée.")
        out = std_refs.check(tex, self.records, self.verdicts, CFG)
        bases = [m["base"] for m in out["mentions"]]
        self.assertIn("X-99.9", bases)
        self.assertIn("LQ 2099, c. 9", bases)
        kinds = sorted(f["kind"] for f in out["findings"])
        self.assertEqual(kinds, ["cited_not_required", "not_fetched"])  # Loi 25 not fetched here
        self.assertEqual(sorted(c["key"] for c in out["cites"]), ["lq2099c9", "rlrqx999"])


if __name__ == "__main__":
    unittest.main()
