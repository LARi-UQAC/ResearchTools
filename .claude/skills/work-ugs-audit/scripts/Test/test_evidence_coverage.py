# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude (Anthropic)
# Created: 2026-12-27
"""Every part of a fictitious report reaches the grader, and a part that does not is found. No model, no network."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import evidence_coverage as ec
import ugs_revise
import ugs_sections
from ugs_text import StepContext

MARK = "==> picture [10 x 10] intentionally omitted <=="
PAGES = ["contents list", "1 Method\ntext a\n2 Extra\ntext b\n3 Result\ntext c", f"text d\n{MARK}", "annex e"]


def heading(hid, page, line, title):
    return {"id": hid, "page": page, "line": line, "level": 1, "depth": 1, "title": title, "first_on_page": line == 0}


def sections():
    """I01 holds the method, I02 the result; the heading `2 Extra` and page 4 are in no item, page 1 is a contents list."""
    return {"headings": [heading("S01", 2, 0, "1 Method"), heading("S02", 2, 2, "2 Extra"), heading("S03", 2, 4, "3 Result")],
            "items": {"I01": {"status": "ok", "ranges": [{"start": "S01", "stop": "S02"}], "pages": [2]},
                      "I02": {"status": "ok", "ranges": [{"start": "S03", "stop": ugs_sections.END}], "pages": [2, 3]}},
            "uncovered": {"pages": [1, 4], "none": [1]}}


def record(item_id, sent, score=10, verdict="present", **more):
    return dict({"item_id": item_id, "status": "rated", "score": score, "pages_sent": sent,
                 "elements": [{"element": "x", "verdict": verdict, "effective": verdict}]}, **more)


def ctx(window=1000):
    return StepContext(prompts={"complete_item": "{{ITEM}}{{SECTIONS}}{{LEVELS}}{{LANGUAGE_OF_REPORT}}{{CALIBRATION_NOTE}}"}, schemas={},
                       levels={}, window_tokens=window, reserve_tokens=0, count=lambda s: s.count("text") + s.count("annex"),
                       grade_retries=0, audit_retries=0, min_word_len=3)


ITEM = {"id": "I01", "title": "Method", "max_points": 10, "text": "the method"}


class Check(unittest.TestCase):
    def run_check(self, result, items, elements=(), notes=None):
        return ec.check(PAGES, result, {"items": items}, [1, 2, 3, 4], list(elements), notes or {})

    def test_the_text_between_two_sections_and_a_forgotten_page_are_found(self):
        out = self.run_check(sections(), [record("I01", [2]), record("I02", [2, 3])])
        self.assertFalse(out["complete"])
        self.assertEqual((out["unread_pages"], out["set_aside_pages"]), ([2, 4], [1]))
        self.assertEqual(out["characters"]["unread"], len("2 Extra") + len("text b") + len("annex e"))

    def test_after_completion_nothing_is_left(self):
        done = ec.complete_sections(sections(), PAGES, [1, 2, 3, 4], set())
        out = self.run_check(done, [record(i, done["items"][i]["pages"]) for i in ("I01", "I02")])
        self.assertTrue(out["complete"])
        self.assertEqual(out["characters"]["unread"], 0)
        self.assertEqual(done["items"]["I01"]["whole_pages"], [2])
        self.assertEqual(done["items"]["I02"]["added_pages"], [4])
        self.assertEqual(sections()["items"]["I02"]["pages"], [2, 3])

    def test_completion_twice_changes_nothing_more(self):
        once = ec.complete_sections(sections(), PAGES, [1, 2, 3, 4], set())
        self.assertEqual(ec.complete_sections(once, PAGES, [1, 2, 3, 4], set()), once)

    def test_a_contents_page_with_a_figure_is_not_set_aside(self):
        done = ec.complete_sections(sections(), PAGES, [1, 2, 3, 4], {1})
        self.assertIn(1, done["items"]["I01"]["pages"])

    def test_a_grade_that_did_not_run_proves_nothing(self):
        done = ec.complete_sections(sections(), PAGES, [1, 2, 3, 4], set())
        out = self.run_check(done, [record("I01", [2]), record("I02", [2, 3, 4], status="not_run")], [{"page": 3, "element_type": "figure"}])
        self.assertEqual(out["unread_pages"], [3, 4])
        self.assertEqual(out["elements"]["figure"], {"total": 1, "unread": 1})

    def test_a_picture_seen_only_by_its_title_is_named(self):
        self.assertEqual(self.run_check(sections(), [])["pictures"], {"total": 1, "described": 0, "title_only_pages": [3]})
        out = self.run_check(sections(), [], notes={"3": {"pictures": [{"kind": "chart", "description": "d"}]}})
        self.assertEqual(out["pictures"], {"total": 1, "described": 1, "title_only_pages": []})


class Search(unittest.TestCase):
    def search(self, first, answers, window=1000):
        with mock.patch.object(ec, "grade_item", side_effect=answers) as asked:
            out = ec.search_whole_report(ITEM, first, PAGES, [2], None, ctx(window), "en", "")
        self.asked = [call.kwargs["section_pages"] for call in asked.call_args_list]
        return out

    def test_proof_found_elsewhere_raises_the_grade_and_keeps_the_first_one(self):
        first = record("I01", [2], 0, "absent")
        out = self.search(first, [record("I01", [1, 2, 3, 4], 10)])
        self.assertEqual((out["score"], out["revision"], out["revised_from"], out["completed_pages"]), (10, "completed", first, [1, 2, 3, 4]))

    def test_a_lower_or_equal_grade_never_replaces_the_first(self):
        first = record("I01", [2], 5, "partial")
        out = self.search(first, [record("I01", [1, 2, 3, 4], 0, "absent")])
        self.assertEqual((out["score"], "revision" in out, out["completed_pages"]), (5, False, [1, 2, 3, 4]))

    def test_no_question_for_a_full_item_or_one_already_searched(self):
        for first in (record("I01", [2]), record("I01", [2], 0, "absent", completed_pages=[1])):
            self.assertEqual(self.search(first, []), first)

    def test_a_long_report_is_read_in_several_questions_and_no_page_is_left(self):
        out = self.search(record("I01", [2], 0, "absent"), [record("I01", [], 0, "absent")] * 4, window=3)
        self.assertGreater(len(self.asked), 1)
        self.assertEqual(sorted(p for window in self.asked for p in window), [1, 2, 3, 4])
        self.assertEqual(out["completed_pages"], [1, 2, 3, 4])


class InlineDescription(unittest.TestCase):
    def test_the_description_sits_on_the_line_of_its_picture_and_no_line_moves(self):
        text = f"a\n{MARK}\nb\n{MARK}"
        out = ugs_revise.augment_pages([text], {1: [{"kind": "chart", "description": "one\nline"}, {"kind": "photo", "description": "two"}]}, inline=True)[0]
        lines = out.split("\n")
        self.assertEqual(len(lines), 4)
        self.assertIn("Picture 1 (chart", lines[1])
        self.assertIn("one line", lines[1])
        self.assertIn("two", lines[3])

    def test_the_schema_and_prompts_are_files_of_the_skill(self):
        prompts = Path(ec.__file__).resolve().parent.parent / "prompts"
        for name in (ec.COMPLETE_PROMPT, ec.NOTE_PROMPT):
            self.assertTrue((prompts / f"{name}.md").is_file())
        text = (prompts / "complete_item.md").read_text(encoding="utf-8")
        for slot in ("ITEM", "SECTIONS", "LEVELS", "LANGUAGE_OF_REPORT", "CALIBRATION_NOTE"):
            self.assertIn("{{" + slot + "}}", text)


if __name__ == "__main__":
    unittest.main()
