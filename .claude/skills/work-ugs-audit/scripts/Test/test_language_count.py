# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
Offline tests of language_count.py (Issue #126, plan 42 part C, owner 2026-12-07): the reproducible count of the language
errors by class O, G, V, S, P, C, the average per page, the penalty band and the penalty points. No model, no network.
Fictitious text only (R34). Written before the module, so every test fails until it exists (R20).
"""
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import language_count

SKILL = Path(__file__).resolve().parent.parent.parent
CLASSES = list("OGVSPC")


def finding(code, page=1):
    return {"page": page, "kind": "language", "code": code, "quote": "mot", "rect": None, "comment": "x"}


def doc(per_page, not_run=()):
    """A language.json: per_page maps a page number to the list of class codes found on it; pages in not_run did not run."""
    pages = {str(number): {"annotations": [finding(code, number) for code in codes], "rejected": 0, "not_run": False}
             for number, codes in per_page.items()}
    for number in not_run:
        pages[str(number)] = {"annotations": [], "rejected": 0, "not_run": True}
    annotations = [note for number in sorted(pages, key=int) for note in pages[number]["annotations"]]
    return {"annotations": annotations, "rejected": 0, "not_run": sorted(int(n) for n in not_run), "pages": pages}


def many(errors, pages):
    """A document of `pages` pages holding `errors` errors of class O, spread over the first pages."""
    per_page = {number: [] for number in range(1, pages + 1)}
    for index in range(errors):
        per_page[index % pages + 1].append("O")
    return doc(per_page)


class BandTests(unittest.TestCase):
    """The owner's bands: under 1.5 none, 1.5 to 2 is 2 percent, 2 to 2.5 is 5, 2.5 and more is 10."""

    def percent(self, errors, pages):
        return language_count.count_language(many(errors, pages), CLASSES, language_count.load_bands())["penalty_percent"]

    def test_every_edge_of_every_band_in_both_directions(self):
        cases = [(0, 10, 0), (14, 10, 0), (149, 100, 0), (15, 10, 2), (3, 2, 2), (150, 100, 2), (19, 10, 2), (199, 100, 2),
                 (20, 10, 5), (4, 2, 5), (200, 100, 5), (24, 10, 5), (249, 100, 5), (25, 10, 10), (5, 2, 10),
                 (250, 100, 10), (100, 10, 10)]
        for errors, pages, expected in cases:
            with self.subTest(errors=errors, pages=pages):
                self.assertEqual(self.percent(errors, pages), expected)

    def test_the_band_is_chosen_on_the_exact_average_never_on_the_rounded_one(self):
        # 1.4999 shows as 1.5 with two decimals and still gives no penalty.
        result = language_count.count_language(many(14999, 10000), CLASSES, language_count.load_bands())
        self.assertEqual(result["penalty_percent"], 0)
        self.assertEqual(result["average"], 1.5)

    def test_the_shipped_bands_are_the_owners_with_a_provenance(self):
        data = json.loads((SKILL / "assets" / "language_penalty.json").read_text(encoding="utf-8"))
        self.assertTrue(data["provenance"])
        self.assertEqual([(band["from"], band["percent"]) for band in data["bands"]],
                         [("0", 0), ("1.5", 2), ("2", 5), ("2.5", 10)])

    def test_a_bands_file_that_is_not_increasing_or_does_not_start_at_zero_is_refused(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        for name, bands in (("down", [{"from": "0", "percent": 0}, {"from": "2", "percent": 5}, {"from": "1.5", "percent": 2}]),
                            ("start", [{"from": "1", "percent": 0}]), ("none", []), ("word", [{"from": "x", "percent": 0}])):
            with self.subTest(name=name):
                path = folder / (name + ".json")
                path.write_text(json.dumps({"provenance": "p", "bands": bands, "points_decimals": 2, "average_decimals": 2}),
                                encoding="utf-8")
                with self.assertRaises(ValueError):
                    language_count.load_bands(path)

    def test_a_missing_key_of_the_bands_file_is_named(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        path = folder / "bands.json"
        path.write_text(json.dumps({"provenance": "p", "bands": [{"from": "0", "percent": 0}]}), encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            language_count.load_bands(path)
        self.assertIn("points_decimals", str(caught.exception))


class CountTests(unittest.TestCase):

    def count(self, language_doc):
        return language_count.count_language(language_doc, CLASSES, language_count.load_bands())

    def test_the_errors_are_counted_by_class_in_the_order_of_the_table_with_zeros(self):
        result = self.count(doc({1: ["O", "O", "G"], 2: ["P"], 3: []}))
        self.assertEqual(list(result["by_class"].items()),
                         [("O", 2), ("G", 1), ("V", 0), ("S", 0), ("P", 1), ("C", 0)])
        self.assertEqual((result["total"], result["pages_judged"]), (4, 3))
        self.assertAlmostEqual(result["average"], 1.33, places=2)
        self.assertTrue(result["complete"])

    def test_a_page_with_a_record_is_judged_even_with_no_error_and_a_page_with_no_record_is_not(self):
        # A cover page of mode none and a blank page have no record: they are not pages judged.
        result = self.count(doc({2: [], 3: ["S"]}))
        self.assertEqual(result["pages_judged"], 2)

    def test_the_total_is_the_sum_of_the_classes(self):
        result = self.count(doc({1: list("OGVSPC"), 2: list("OOG")}))
        self.assertEqual(result["total"], sum(result["by_class"].values()))

    def test_a_page_that_did_not_run_makes_the_count_incomplete_and_gives_no_penalty(self):
        result = self.count(doc({1: ["O"] * 9, 2: []}, not_run=[3]))
        self.assertFalse(result["complete"])
        self.assertEqual(result["pages_not_run"], [3])
        self.assertIsNone(result["penalty_percent"])
        self.assertEqual(result["total"], 9)  # what was answered is still counted

    def test_a_code_outside_the_six_is_refused_with_the_remedy(self):
        with self.assertRaises(language_count.LanguageCountError) as caught:
            self.count(doc({1: ["SP"]}))
        self.assertIn("SP", str(caught.exception))
        self.assertIn("language step", str(caught.exception))

    def test_a_file_with_no_page_records_is_refused(self):
        with self.assertRaises(language_count.LanguageCountError):
            self.count({"annotations": [finding("O")], "rejected": 0, "not_run": []})

    def test_no_page_judged_is_refused_and_never_a_division_by_zero(self):
        with self.assertRaises(language_count.LanguageCountError):
            self.count(doc({}))

    def test_every_page_not_run_gives_an_incomplete_count_with_no_average_never_a_crash(self):
        # Review round 1 of plan 42: a language step blocked on every page must not stop the assembly of the report.
        result = self.count(doc({}, not_run=[1, 2]))
        self.assertFalse(result["complete"])
        self.assertEqual((result["total"], result["pages_judged"], result["pages_not_run"]), (0, 0, [1, 2]))
        self.assertIsNone(result["average"])
        self.assertIsNone(result["penalty_percent"])

    def test_a_rejected_finding_is_not_an_error(self):
        # The rejected findings are counted by the language step in `rejected` and are not in the annotations.
        language_doc = doc({1: ["O"]})
        language_doc["rejected"] = 7
        language_doc["pages"]["1"]["rejected"] = 7
        self.assertEqual(self.count(language_doc)["total"], 1)

    def test_an_error_placed_on_the_next_page_is_counted_once(self):
        language_doc = doc({1: [], 2: []})
        language_doc["pages"]["1"]["annotations"] = [finding("G", page=2)]  # an error found in the words completed from page 2
        language_doc["annotations"] = [finding("G", page=2)]
        self.assertEqual(self.count(language_doc)["total"], 1)

    def test_the_same_file_gives_the_same_result_every_time(self):
        language_doc = doc({1: ["O", "V"], 2: ["C"], 3: []})
        first = json.dumps(self.count(language_doc), sort_keys=True)
        self.assertEqual(first, json.dumps(self.count(language_doc), sort_keys=True))


class PointsTests(unittest.TestCase):

    def test_the_penalty_is_a_share_of_the_maximum_of_the_grid_whatever_its_value(self):
        for percent, maximum, expected in ((2, "24.5", "0.49"), (5, "24.5", "1.23"), (10, "24.5", "2.45"),
                                           (10, "100", "10.00"), (0, "24.5", "0.00"), (10, "40", "4.00")):
            with self.subTest(percent=percent, maximum=maximum):
                self.assertEqual(language_count.penalty_points(percent, Decimal(maximum)), Decimal(expected))

    def test_no_percent_or_no_maximum_gives_no_points_and_a_negative_maximum_is_refused(self):
        self.assertIsNone(language_count.penalty_points(None, Decimal("24.5")))
        self.assertIsNone(language_count.penalty_points(5, None))
        with self.assertRaises(ValueError):
            language_count.penalty_points(5, Decimal("-1"))


class CommandLineTests(unittest.TestCase):

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)

    def write(self, language_doc, name="language.json"):
        path = self.folder / name
        path.write_text(json.dumps(language_doc), encoding="utf-8")
        return path

    def run_main(self, *argv):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = language_count.main(list(map(str, argv)))
        return code, buffer.getvalue()

    def test_the_command_writes_the_same_bytes_on_two_runs(self):
        source = self.write(doc({1: ["O", "G"], 2: ["P"]}))
        out = self.folder / "language_count.json"
        self.assertEqual(self.run_main("--language", source, "--out", out)[0], 0)
        first = out.read_bytes()
        self.run_main("--language", source, "--out", out)
        self.assertEqual(out.read_bytes(), first)

    def test_the_json_output_carries_the_class_counts_the_average_and_the_penalty(self):
        source = self.write(doc({1: ["O"] * 5, 2: []}))
        code, text = self.run_main("--language", source, "--json", "--max-points", "24.5")
        result = json.loads(text)
        self.assertEqual(code, 0)
        self.assertEqual((result["total"], result["penalty_percent"]), (5, 10))
        self.assertEqual(result["penalty_points"], "2.45")
        self.assertEqual(result["by_class"]["O"], 5)

    def test_an_incomplete_count_exits_1_and_a_refusal_exits_2(self):
        self.assertEqual(self.run_main("--language", self.write(doc({1: []}, not_run=[2])))[0], 1)
        self.assertEqual(self.run_main("--language", self.write(doc({1: ["SP"]}), "old.json"))[0], 2)
        self.assertEqual(self.run_main("--language", self.folder / "missing.json")[0], 2)

    def test_a_maximum_that_is_not_a_positive_number_is_refused(self):
        source = self.write(doc({1: ["O"]}))
        for bad in ("abc", "-3", "0"):
            with self.subTest(bad=bad):
                self.assertEqual(self.run_main("--language", source, "--max-points", bad)[0], 2)

    def test_the_command_reads_the_six_classes_from_the_shared_table(self):
        classes = language_count.class_codes()
        self.assertEqual(classes, CLASSES)


if __name__ == "__main__":
    unittest.main()
