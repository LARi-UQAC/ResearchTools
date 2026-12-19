# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-10

"""
Offline tests of std_common and std_csa: the configuration reader, the HTML tree, the CSA
designation rules and the two page readers. Fictitious pages only (R34), no network.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import std_common  # noqa: E402
import std_csa  # noqa: E402

FIX = HERE / "fixtures"
PRODUCT_URL = "https://store.csastandards.org/fr/store/product/CSA_Z999%3A24/"
SEARCH_URL = "https://store.csastandards.org/fr/store/search-results/?search=Z999"


def _cfg():
    return std_common.load_config()


class ConfigTests(unittest.TestCase):
    def test_shipped_config_loads_with_a_csa_provider(self):
        cfg = _cfg()
        self.assertIn("csa", cfg["providers"])
        self.assertEqual(cfg["attempts"][0]["name"], "background")
        self.assertFalse(cfg["attempts"][0]["headed"])
        self.assertEqual(len(cfg["attempts"]), 4)  # one background try, three fallbacks

    def test_every_key_carries_provenance(self):
        raw = json.loads(std_common.CONFIG_PATH.read_text(encoding="utf-8"))
        for key, entry in raw.items():
            self.assertTrue(str(entry.get("provenance", "")).strip(), key)

    def test_missing_key_is_named(self):
        raw = json.loads(std_common.CONFIG_PATH.read_text(encoding="utf-8"))
        del raw["page_delay_s"]
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "c.json"
            p.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaisesRegex(std_common.ConfigError, "page_delay_s"):
                std_common.load_config(p)

    def test_provider_without_a_common_key_is_refused(self):
        raw = json.loads(std_common.CONFIG_PATH.read_text(encoding="utf-8"))
        del raw["providers"]["value"]["csa"]["cite_key_pattern"]
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "c.json"
            p.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaisesRegex(std_common.ConfigError, "cite_key_pattern"):
                std_common.load_config(p)

    def test_provider_without_a_key_its_adapter_needs_is_refused(self):
        block = dict(_cfg()["providers"]["csa"])
        del block["designation_pattern"]
        with self.assertRaisesRegex(std_common.ConfigError, "designation_pattern"):
            std_common.check_adapter_keys(std_csa, block, "csa")
        std_common.check_adapter_keys(std_csa, _cfg()["providers"]["csa"], "csa")  # control

    def test_unknown_kind_is_refused(self):
        raw = json.loads(std_common.CONFIG_PATH.read_text(encoding="utf-8"))
        raw["providers"]["value"]["csa"]["kind"] = "guideline"
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "c.json"
            p.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaisesRegex(std_common.ConfigError, "kind"):
                std_common.load_config(p)

    def test_unknown_provider_is_named(self):
        with self.assertRaisesRegex(std_common.ConfigError, "iso"):
            std_common.provider_config(_cfg(), "iso")


class CommonTests(unittest.TestCase):
    def test_tree_reads_nested_text_without_scripts(self):
        root = std_common.parse_html("<div><p>A&nbsp;b</p><script>x=1</script><br><p>c</p></div>")
        self.assertEqual(root.find(tag="div").text(), "A b c")

    def test_unclosed_and_stray_tags_do_not_break_the_tree(self):
        root = std_common.parse_html("<ul><li>one<li>two</ul></span><p>after")
        self.assertEqual(root.find(tag="p").text(), "after")

    def test_a_page_of_unclosed_tags_does_not_exhaust_the_stack(self):
        # Review round 2, finding 2: each unclosed <p> nests inside the previous one, and
        # the recursive walks raised RecursionError at about a thousand of them. The depth
        # here is well past the interpreter's recursion limit, whatever it is set to.
        depth = sys.getrecursionlimit() * 3
        root = std_common.parse_html("<div>" + "<p>x" * depth + "</div><span id='end'>fin</span>")
        self.assertEqual(root.find(id_="end").text(), "fin")
        self.assertEqual(root.find(tag="div").text().count("x"), depth)
        self.assertEqual(len(root.find_all(tag="p")), depth)

    def test_key_shape_is_enforced(self):
        self.assertEqual(std_common.check_key("csa2023z432"), "csa2023z432")
        for bad in ("CSA2023", "csa-2023", "../x", "c"):
            with self.assertRaises(ValueError):
                std_common.check_key(bad)

    def test_contained_path_refuses_an_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(str(std_common.contained_path(tmp, "a.json")).endswith("a.json"))
            with self.assertRaises(ValueError):
                std_common.contained_path(tmp, "../escape.json")

    def test_edition_year(self):
        self.assertEqual(std_common.edition_year("23"), 2023)
        self.assertEqual(std_common.edition_year("94"), 1994)
        self.assertEqual(std_common.edition_year("2015"), 2015)
        self.assertIsNone(std_common.edition_year(None))


class DesignationTests(unittest.TestCase):
    def setUp(self):
        self.p = _cfg()["providers"]["csa"]

    def test_spellings_of_one_standard_share_a_base(self):
        for text in ("CSA Z432:F23", "CSA Z432:23", "Z432-23"):
            n = std_csa.normalize(text, self.p)
            self.assertEqual((n["base"], n["edition_year"]), ("Z432", 2023), text)
        self.assertTrue(std_csa.normalize("CSA Z432:F23", self.p)["french"])

    def test_reaffirmed_and_numbered_designations(self):
        n = std_csa.normalize("Z432-16 (R2021)", self.p)
        self.assertEqual((n["base"], n["edition_year"], n["reaffirmed"]), ("Z432", 2016, 2021))
        n = std_csa.normalize("CSA C22.2 NO. 250.4:23", self.p)
        self.assertEqual(n["base"], "C22.2 NO. 250.4")
        n = std_csa.normalize("CAN/CSA-Z1002-12", self.p)
        self.assertEqual((n["base"], n["edition_year"]), ("Z1002", 2012))

    def test_text_that_is_not_a_designation(self):
        self.assertIsNone(std_csa.normalize("Protection des machines", self.p))

    def test_mentions_in_a_sentence(self):
        found = std_csa.mentions("selon la norme CSA Z432:F23 et CAN/CSA-Z1002-12.", self.p)
        self.assertEqual([m["base"] for m in found], ["Z432", "Z1002"])

    def test_key(self):
        self.assertEqual(std_csa.make_key("csa", 2023, "C22.2 NO. 250.4"), "csa2023c222no2504")


class ProductPageTests(unittest.TestCase):
    def setUp(self):
        self.p = _cfg()["providers"]["csa"]
        html = (FIX / "product_fr.html").read_text(encoding="utf-8")
        self.rec = std_csa.parse_product(html, PRODUCT_URL, self.p)

    def test_identification(self):
        r = self.rec
        self.assertEqual(r["key"], "csa2024z999")
        self.assertEqual(r["designation"], "CSA Z999:F24")
        self.assertEqual(r["title"], "Exemple fictif & sécurité des convoyeurs")
        self.assertEqual((r["year"], r["publisher"], r["languages"]), (2024, "CSA", "Anglais, Français"))

    def test_every_page_count_kept_and_scripts_ignored(self):
        self.assertEqual(self.rec["pages"], [120, 128])

    def test_status_from_history_by_base_and_year(self):
        self.assertEqual(self.rec["status"], "current")
        hist = self.rec["edition_history"]
        self.assertEqual([(h["year"], h["status"]) for h in hist], [(2024, "current"), (2018, "withdrawn")])
        self.assertTrue(hist[1]["url"].startswith("https://store.csastandards.org/"))

    def test_preface_scope_in_paragraphs(self):
        text = self.rec["preface_scope"]
        self.assertIn("convoyeurs à bande fixes", text)
        self.assertIn("ne s’applique pas aux convoyeurs mobiles", text)
        self.assertNotIn("\n\n\n", text)

    def test_related_products_with_status(self):
        rel = self.rec["related"]
        self.assertEqual([(x["designation"], x["status"]) for x in rel],
                         [("CSA Z998:F20 (C2025)", "current"), ("CSA Z997-10", "withdrawn")])

    def test_page_without_heading_is_refused(self):
        with self.assertRaises(std_common.ParseError):
            std_csa.parse_product("<html><body><p>Attention Required</p></body></html>",
                                  PRODUCT_URL, self.p)


class SearchPageTests(unittest.TestCase):
    def setUp(self):
        self.p = _cfg()["providers"]["csa"]
        html = (FIX / "search_fr.html").read_text(encoding="utf-8")
        self.cards = std_csa.parse_search(html, SEARCH_URL, self.p)

    def test_cards_typed_and_foreign_host_dropped(self):
        self.assertEqual(len(self.cards), 3)
        self.assertEqual([c["is_standard"] for c in self.cards], [True, True, False])
        self.assertTrue(all(c["url"].startswith("https://store.csastandards.org/")
                            for c in self.cards))

    def test_card_fields(self):
        c = self.cards[0]
        self.assertEqual((c["base"], c["french"], c["year"], c["edition_year"]), ("Z999", True, 2024, 2024))
        self.assertEqual(c["related_standard"], "Z999")


if __name__ == "__main__":
    unittest.main()
