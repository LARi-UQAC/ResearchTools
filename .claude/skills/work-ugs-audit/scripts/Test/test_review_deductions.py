# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
Offline tests of review_deductions.py (Issue #126, plan 44 Task 3, owner 2026-12-07): each problem takes 20 percent of the
value of the element it is charged to, and an element never goes below 0. The owner's example is the reference. Decimal
arithmetic, no model. Written before the module (R20).
"""
import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import review_deductions as rd

SHARE, STEP = "0.2", "0.001"
TWO = [{"id": "E1", "credit": 1}, {"id": "E2", "credit": 1}]


def problems(*ids):
    return [{"element": i, "place": "somewhere"} for i in ids]


def apply(maximum, elements, charged, share=SHARE):
    return rd.deduct(maximum, elements, problems(*charged), share, STEP)


class OwnerExampleTests(unittest.TestCase):
    """An item out of 4 with two elements of 2 points."""

    def test_one_problem_takes_0_4_and_two_take_0_8_and_four_take_1_6(self):
        for count, points in ((1, "0.400"), (2, "0.800"), (4, "1.600")):
            with self.subTest(count=count):
                result = apply(4, TWO, ["E1"] * count)
                self.assertEqual(result["points"], Decimal(points))
                self.assertEqual(result["score_after"], Decimal("4.000") - Decimal(points))

    def test_five_problems_take_the_whole_element_and_six_take_no_more(self):
        for count in (5, 6, 9):
            with self.subTest(count=count):
                result = apply(4, TWO, ["E1"] * count)
                self.assertEqual(result["points"], Decimal("2.000"))
                self.assertEqual(result["score_after"], Decimal("2.000"))  # the other element is untouched
                self.assertEqual(result["deductions"][0]["requested"], Decimal(count) * Decimal("0.4"))

    def test_the_other_element_is_untouched_and_two_elements_each_lose_their_own(self):
        result = apply(4, TWO, ["E1", "E1", "E2"])
        self.assertEqual([(d["element"], d["problems"], d["points"]) for d in result["deductions"]],
                         [("E1", 2, Decimal("0.800")), ("E2", 1, Decimal("0.400"))])
        self.assertEqual(result["points"], Decimal("1.200"))


class OtherCasesTests(unittest.TestCase):

    def test_a_partial_element_loses_at_most_what_it_has(self):
        elements = [{"id": "E1", "credit": "0.5"}, {"id": "E2", "credit": 1}]  # E1 holds 1 point of its 2
        result = apply(4, elements, ["E1"] * 4)  # four problems ask 1.6, E1 has 1
        self.assertEqual(result["deductions"][0]["points"], Decimal("1.000"))
        self.assertEqual(result["score_before"], Decimal("3.000"))
        self.assertEqual(result["score_after"], Decimal("2.000"))

    def test_an_element_already_at_zero_loses_nothing_but_the_problem_is_still_recorded(self):
        elements = [{"id": "E1", "credit": 0}, {"id": "E2", "credit": 1}]
        result = apply(4, elements, ["E1", "E1"])
        self.assertEqual(result["points"], Decimal("0.000"))
        self.assertEqual(result["deductions"][0]["problems"], 2)
        self.assertEqual(result["score_after"], result["score_before"])

    def test_an_item_with_one_element_is_charged_to_that_element(self):
        result = apply(10, [{"id": "E1", "credit": 1}], ["E1", "E1", "E1"])
        self.assertEqual(result["points"], Decimal("6.000"))

    def test_the_value_of_an_element_is_the_maximum_shared_and_the_sum_is_exact(self):
        elements = [{"id": f"E{i}", "credit": 1} for i in range(1, 8)]  # 7 elements of 12.25 / 7 = 1.75
        result = apply("12.25", elements, ["E1"])
        self.assertEqual(result["points"], Decimal("0.350"))
        self.assertEqual(rd.element_value("12.25", 7), Decimal("1.75"))

    def test_a_rate_of_zero_changes_nothing(self):
        result = apply(4, TWO, ["E1"] * 5, share="0")
        self.assertEqual((result["points"], result["score_after"]), (Decimal("0.000"), Decimal("4.000")))

    def test_no_problem_gives_no_deduction(self):
        result = apply(4, TWO, [])
        self.assertEqual((result["deductions"], result["points"]), ([], Decimal("0")))

    def test_the_same_inputs_give_the_same_result_every_time(self):
        self.assertEqual(apply(4, TWO, ["E1", "E2", "E1"]), apply(4, TWO, ["E1", "E2", "E1"]))

    def test_a_problem_charged_to_an_element_the_item_lacks_is_refused_by_name(self):
        with self.assertRaises(rd.DeductionError) as caught:
            apply(4, TWO, ["E9"])
        self.assertIn("E9", str(caught.exception))

    def test_bad_inputs_are_refused(self):
        for bad in (lambda: rd.deduct(4, [], [], SHARE, STEP), lambda: rd.deduct("x", TWO, [], SHARE, STEP),
                    lambda: rd.deduct(4, TWO, [], "-1", STEP), lambda: rd.deduct(4, TWO, [], SHARE, "0"),
                    lambda: rd.deduct(4, [{"id": "E1", "credit": 2}], [], SHARE, STEP),
                    lambda: rd.deduct(4, [{"id": "E1", "credit": 1}, {"id": "E1", "credit": 1}], [], SHARE, STEP)):
            with self.subTest(bad=bad):
                with self.assertRaises(rd.DeductionError):
                    bad()


if __name__ == "__main__":
    unittest.main()
