# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-12

"""
Offline tests of ugs_ask.ask (Issue #126, 2026-12-12). Measured on the real R01: a vision answer cut at the reply reserve
(4096 tokens, a string that never ends) came back identical on every retry, because the bridge is seeded and the prompt did not
change, so one equation blocked the review step for good. A retry after an unreadable answer now says so. Fictitious data (R34).
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ugs_ask
from ugs_bridge import NotRun
from ugs_text import StepContext


def ctx(retries=2):
    return StepContext(prompts={}, schemas={}, levels={}, window_tokens=1000, reserve_tokens=100, count=lambda s: 1,
                       grade_retries=retries, audit_retries=retries, min_word_len=3)


class Script:
    def __init__(self, *outcomes):
        self.outcomes, self.prompts = list(outcomes), []

    def __call__(self, prompt, schema, images=None):
        self.prompts.append(prompt)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


ok = lambda answer: (answer, None) if answer.get("x") else (None, "x is missing")  # noqa: E731


class AskTests(unittest.TestCase):
    def test_a_retry_after_an_unreadable_answer_changes_the_prompt_so_the_same_cut_answer_is_not_asked_again(self):
        call = Script(NotRun("unparsable", "cut"), {"x": 1})
        self.assertEqual(ugs_ask.ask(call, "Q", {}, None, ctx(), ok), {"x": 1})
        self.assertEqual(call.prompts[0], "Q")
        self.assertNotEqual(call.prompts[1], "Q")
        self.assertTrue(call.prompts[1].startswith("Q"))
        self.assertIn("could not be read", call.prompts[1])

    def test_a_timeout_is_asked_again_with_the_same_prompt_and_an_invalid_answer_keeps_its_fault_note(self):
        call = Script(NotRun("timeout", "slow"), {"y": 1}, {"x": 1})
        self.assertEqual(ugs_ask.ask(call, "Q", {}, None, ctx(), ok), {"x": 1})
        self.assertEqual(call.prompts[1], "Q")
        self.assertIn("x is missing", call.prompts[2])

    def test_an_answer_that_stays_unreadable_raises_its_refusal_and_an_unreachable_model_is_not_retried(self):
        call = Script(NotRun("unparsable", "cut"), NotRun("unparsable", "cut"), NotRun("unparsable", "cut"))
        with self.assertRaises(NotRun) as caught:
            ugs_ask.ask(call, "Q", {}, None, ctx(), ok)
        self.assertEqual((caught.exception.kind, len(call.prompts)), ("unparsable", 3))
        down = Script(NotRun("unreachable", "down"))
        with self.assertRaises(NotRun):
            ugs_ask.ask(down, "Q", {}, None, ctx(), ok)
        self.assertEqual(len(down.prompts), 1)

    def test_a_retry_after_a_schema_refusal_names_its_fault_so_the_seeded_model_does_not_repeat_itself(self):
        # Measured 2026-12-18 on a real R05 page: the bridge refused the same answer three times (467 tokens each), the
        # prompt being identical and the bridge seeded. The reason holds paths and types only, never reply text.
        call = Script(NotRun("invalid", "visuals: expected type ['array'], got str"), {"x": 1})
        self.assertEqual(ugs_ask.ask(call, "Q", {}, None, ctx(), ok), {"x": 1})
        self.assertEqual(call.prompts[0], "Q")
        self.assertTrue(call.prompts[1].startswith("Q"))
        self.assertIn("visuals: expected type", call.prompts[1])

    def test_ask_usable_gives_none_when_every_attempt_was_a_retryable_refusal_and_still_raises_an_unreachable_model(self):
        # Measured 2026-12-18: a page check stopped a whole batch because the bridge refused the answer on every attempt.
        refusing = Script(NotRun("invalid", "x: expected type ['string'], got int"), NotRun("invalid", "same"), NotRun("invalid", "same"))
        self.assertIsNone(ugs_ask.ask_usable(refusing, "Q", {}, None, ctx(), ok))
        self.assertEqual(len(refusing.prompts), 3)
        down = Script(NotRun("unreachable", "down"))
        with self.assertRaises(NotRun):
            ugs_ask.ask_usable(down, "Q", {}, None, ctx(), ok)
        self.assertEqual(ugs_ask.ask_usable(Script({"x": 1}), "Q", {}, None, ctx(), ok), {"x": 1})


if __name__ == "__main__":
    unittest.main()
