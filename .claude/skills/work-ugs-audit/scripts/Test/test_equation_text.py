# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-11

"""
Offline tests of equation_text.py (Issue #126, plan 44 Task 0a, owner 2026-12-09): the equations of a PDF page listed
from the math fonts of its text layer, and written into the page markdown in place of the picture marks the converter
leaves. A fictitious PyMuPDF structure is passed, so no PDF is needed. Fictitious text (R34). Written before the module.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import equation_text

SKILL = Path(__file__).resolve().parent.parent.parent

SETTINGS = {"math_fonts": ["CambriaMath"], "symbol_fonts": ["Symbol", "MT-Extra"], "min_math_share": 0.5,
            "group_gap_pt": 2.0, "mark_size_tolerance_pt": 4.0, "right_zone_ratio": 0.8, "max_number": 1000}


def span(text, font="TimesNewRoman", x0=100.0, x1=200.0, y0=0.0, y1=10.0):
    return {"text": text, "font": font, "bbox": [x0, y0, x1, y1]}


def line(spans):
    xs = [s["bbox"][0] for s in spans] + [s["bbox"][2] for s in spans]
    ys = [s["bbox"][1] for s in spans] + [s["bbox"][3] for s in spans]
    return {"bbox": [min(xs), min(ys), max(xs), max(ys)], "spans": spans}


def text_line(text, y0, y1=None, x0=90.0, x1=520.0):
    return line([span(text, "TimesNewRoman", x0, x1, y0, y1 if y1 is not None else y0 + 12)])


def math_line(text, y0, y1, x0=200.0, x1=400.0, font="CambriaMath"):
    return line([span(text, font, x0, x1, y0, y1)])


def page(lines, width=612.0):
    return {"width": width, "height": 792.0, "blocks": [{"type": 0, "lines": lines}]}


MARK = "**==> picture [{w} x {h}] intentionally omitted <==**"


class FindTests(unittest.TestCase):

    def find(self, lines, number=13):
        return equation_text.find_equations(page(lines), number, SETTINGS)

    def test_overlapping_math_lines_are_one_equation_and_a_gap_makes_two(self):
        found = self.find([text_line("Intro text.", 10, 22),
                           math_line("a + b = c", 100, 114),
                           math_line("1", 130, 140, 300, 310), math_line("x", 138, 150, 296, 340), math_line("y", 139, 148, 270, 290)])
        self.assertEqual([e["index"] for e in found["equations"]], [1, 2])
        self.assertEqual(found["equations"][0]["text"], "a + b = c")
        self.assertEqual(found["equations"][1]["lines"], 3)
        self.assertEqual(found["equations"][1]["rect"], [270.0, 130.0, 340.0, 150.0])

    def test_the_text_layer_string_reads_the_lines_top_to_bottom_and_left_to_right(self):
        found = self.find([math_line("b", 134, 146, 300, 310), math_line("a", 130, 142, 250, 260), math_line("c", 120, 132, 280, 290)])
        self.assertEqual(found["equations"][0]["text"], "c a b")

    def test_a_number_in_the_right_zone_is_read_and_one_left_of_it_is_not(self):
        right = line([span("x = 1", "CambriaMath", 200, 300, 100, 114), span("(2)", "TimesNewRoman", 540, 560, 100, 112)])
        self.assertEqual(self.find([right])["equations"][0]["number"], (2,))
        left = line([span("x = 1", "CambriaMath", 200, 300, 100, 114), span("(2)", "TimesNewRoman", 340, 360, 100, 112)])
        self.assertIsNone(self.find([left])["equations"][0]["number"])
        separate = [math_line("x = 1", 100, 114), line([span("(3.1)", "TimesNewRoman", 540, 570, 101, 113)])]
        self.assertEqual(self.find(separate)["equations"][0]["number"], (3, 1))

    def test_a_symbol_font_line_is_a_candidate_and_never_an_equation(self):
        found = self.find([math_line("a", 100, 112), math_line("\u03b1", 200, 212, font="Symbol")])
        self.assertEqual(len(found["equations"]), 1)
        self.assertEqual([c["font"] for c in found["candidates"]], ["Symbol"])

    def test_a_text_line_with_one_math_symbol_is_not_an_equation(self):
        mixed = line([span("the value of", "TimesNewRoman", 90, 300, 50, 62), span("x", "CambriaMath", 300, 310, 50, 62),
                      span("in the text above is chosen", "TimesNewRoman", 310, 520, 50, 62)])
        self.assertEqual(self.find([mixed])["equations"], [])

    def test_a_page_with_no_math_font_has_nothing(self):
        self.assertEqual(self.find([text_line("Plain text.", 10)]), {"equations": [], "candidates": []})

    def test_image_blocks_are_ignored(self):
        data = {"width": 612.0, "height": 792.0, "blocks": [{"type": 1, "bbox": [0, 0, 10, 10]}]}
        self.assertEqual(equation_text.find_equations(data, 1, SETTINGS), {"equations": [], "candidates": []})


class MarkdownTests(unittest.TestCase):

    def equations(self, lines):
        return equation_text.find_equations(page(lines), 13, SETTINGS)["equations"]

    def test_a_picture_mark_of_the_size_of_the_equation_is_replaced_in_order(self):
        eqs = self.equations([math_line("a = b", 100, 113, 200, 288), math_line("c = d", 140, 153, 200, 381)])
        md = "Text before.\n\n" + MARK.format(w=86, h=11) + "\n\nBetween.\n\n" + MARK.format(w=179, h=11) + "\n\nAfter."
        new, report = equation_text.apply_to_markdown(md, eqs, 13, SETTINGS)
        self.assertEqual(new, "Text before.\n\n[equation p13 #1] a = b\n\nBetween.\n\n[equation p13 #2] c = d\n\nAfter.")
        self.assertEqual([r["placement"] for r in report], ["mark", "mark"])

    def test_a_picture_mark_of_another_size_is_a_figure_and_is_kept(self):
        eqs = self.equations([math_line("a = b", 100, 113, 200, 288)])
        figure = MARK.format(w=400, h=300)
        new, _ = equation_text.apply_to_markdown(figure + "\n\n" + MARK.format(w=86, h=11), eqs, 13, SETTINGS)
        self.assertTrue(new.startswith(figure))
        self.assertIn("[equation p13 #1] a = b", new)

    def test_an_equation_with_no_mark_is_inserted_after_the_text_line_above_it(self):
        eqs = self.equations([text_line("The model is given below.", 60), math_line("a = b", 100, 113, 200, 288),
                              text_line("where a is the gain.", 130)])
        eqs[0]["anchor_before"] = equation_text.anchor_text("The model is given below.")
        md = "The model is given below.\n\nwhere a is the gain."
        new, report = equation_text.apply_to_markdown(md, eqs, 13, SETTINGS)
        self.assertEqual(new, "The model is given below.\n[equation p13 #1] a = b\n\nwhere a is the gain.")
        self.assertEqual(report[0]["placement"], "text")

    def test_an_equation_with_no_mark_and_no_anchor_goes_to_the_end_and_says_so(self):
        eqs = self.equations([math_line("a = b", 100, 113, 200, 288)])
        new, report = equation_text.apply_to_markdown("Only text.", eqs, 13, SETTINGS)
        self.assertEqual(new, "Only text.\n\n[equation p13 #1] a = b")
        self.assertEqual(report[0]["placement"], "end")

    def test_a_page_with_no_equation_is_unchanged(self):
        md = "Text.\n\n" + MARK.format(w=400, h=300)
        self.assertEqual(equation_text.apply_to_markdown(md, [], 13, SETTINGS), (md, []))

    def test_a_second_run_changes_nothing(self):
        eqs = self.equations([math_line("a = b", 100, 113, 200, 288)])
        md = "Text.\n\n" + MARK.format(w=86, h=11) + "\n\nEnd."
        once, _ = equation_text.apply_to_markdown(md, eqs, 13, SETTINGS)
        twice, report = equation_text.apply_to_markdown(once, eqs, 13, SETTINGS)
        self.assertEqual(once, twice)
        self.assertEqual([r["placement"] for r in report], ["present"])

    def test_two_equations_of_the_same_size_take_the_marks_in_the_order_of_the_page(self):
        eqs = self.equations([math_line("first", 100, 113, 200, 288), math_line("second", 140, 153, 200, 288)])
        md = MARK.format(w=86, h=11) + "\n\n" + MARK.format(w=86, h=11)
        new, _ = equation_text.apply_to_markdown(md, eqs, 13, SETTINGS)
        self.assertEqual(new, "[equation p13 #1] first\n\n[equation p13 #2] second")

    def test_the_anchor_is_the_start_of_the_text_line_with_spaces_collapsed(self):
        self.assertEqual(equation_text.anchor_text("  The   model\tis given below.  "), "the model is given below.")


class SettingsTests(unittest.TestCase):

    def test_the_shipped_settings_load_with_the_measured_values(self):
        settings = equation_text.load_settings()
        self.assertEqual(settings["math_fonts"], ["CambriaMath"])
        for key in ("symbol_fonts", "min_math_share", "group_gap_pt", "mark_size_tolerance_pt", "right_zone_ratio", "max_number"):
            self.assertIn(key, settings)

    def test_every_equation_key_of_the_shipped_configuration_has_a_provenance(self):
        data = json.loads((SKILL / "assets" / "ugs_config.json").read_text(encoding="utf-8"))
        keys = [key for key in data if key.startswith("equations.")]
        self.assertGreaterEqual(len(keys), 5)
        for key in keys:
            self.assertTrue(data[key]["provenance"].strip(), key)

    def test_a_missing_key_is_named(self):
        path = Path(__file__).parent / "_no_equations_config.json"
        path.write_text(json.dumps({"checks.right_zone_ratio": {"value": 0.8, "provenance": "t"}}), encoding="utf-8")
        self.addCleanup(path.unlink)
        with self.assertRaises(equation_text.EquationTextError) as caught:
            equation_text.load_settings(path)
        self.assertIn("equations.math_fonts", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
