# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-10

"""
Offline tests of std_catalog: the attempt escalation, the human window, the host check, the
choice of a search card, fetch, related, save and the ingest fallback. The browser is a fake
(no Playwright, no network); the pages are the fictitious fixtures (R34).
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import std_catalog  # noqa: E402
import std_common  # noqa: E402
import std_csa  # noqa: E402

FIX = HERE / "fixtures"
BASE = "https://store.csastandards.org"
PRODUCT = (FIX / "product_fr.html").read_text(encoding="utf-8")
SEARCH = (FIX / "search_fr.html").read_text(encoding="utf-8")
BLOCK = "<html><head><title>Attention Required! | Cloudflare</title></head></html>"


class FakePage:
    """A page whose title and content depend on the URL and on the context mode."""

    def __init__(self, world, mode):
        self.world, self.mode, self.url = world, mode, None
        self.title_calls = 0

    def goto(self, url, timeout, wait_until):
        self.url = url
        self.title_calls = 0
        self.world.visits.append((url, self.mode))

    def title(self):
        self.title_calls += 1
        return self.world.title(self.url, self.mode, self.title_calls)

    def content(self):
        return self.world.content(self.url, self.mode)


class FakeContext:
    def __init__(self, world, mode):
        self.world, self.mode, self.pages, self.closed = world, mode, [], False

    def new_page(self):
        page = FakePage(self.world, self.mode)
        self.pages.append(page)
        return page

    def close(self):
        self.closed = True


class World:
    """
    blocked_modes: modes (headed, fresh) that get the Cloudflare page.
    clears_after: in a human window, the title stops being blocked after N reads.
    """

    def __init__(self, blocked_modes=(), clears_after=None, pages=None):
        self.blocked_modes = set(blocked_modes)
        self.clears_after = clears_after
        self.pages = pages or {}
        self.visits = []
        self.launches = []

    def launch(self, headed, fresh):
        self.launches.append((headed, fresh))
        return FakeContext(self, (headed, fresh))

    def _blocked(self, mode, reads):
        if mode not in self.blocked_modes:
            return False
        return self.clears_after is None or reads <= self.clears_after

    def title(self, url, mode, reads):
        return "Attention Required! | Cloudflare" if self._blocked(mode, reads) else "Page"

    def content(self, url, mode):
        for key, html in self.pages.items():
            if key in url:
                return html
        return SEARCH if "search" in url else PRODUCT


class Clock:
    def __init__(self):
        self.t = 0.0
        self.sleeps = []

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s

    def now(self):
        return self.t


def browser_for(world, clock=None):
    clock = clock or Clock()
    return std_catalog.Browser(std_common.load_config(), launcher=world.launch,
                               stopper=lambda: None, sleep=clock.sleep, clock=clock.now), clock


class EscalationTests(unittest.TestCase):
    def test_background_first_when_it_works(self):
        world = World()
        br, _ = browser_for(world)
        html, attempt = br.get(BASE + "/fr/store/product/X/", "heading-primary")
        self.assertEqual(attempt, "background")
        self.assertEqual(world.launches, [(False, False)])
        self.assertIn("heading-primary", html)

    def test_escalates_to_the_fresh_visible_window_and_stays_there(self):
        world = World(blocked_modes=[(False, False), (True, False)])
        br, _ = browser_for(world)
        _, attempt = br.get(BASE + "/a", "heading-primary")
        self.assertEqual(attempt, "visible-fresh")
        self.assertEqual(world.launches, [(False, False), (True, False), (True, True)])
        _, attempt2 = br.get(BASE + "/b", "heading-primary")
        self.assertEqual(attempt2, "visible-fresh")
        self.assertEqual(len(world.launches), 3)  # no relaunch, no step back down

    def test_every_attempt_failing_names_each_failure(self):
        world = World(blocked_modes=[(False, False), (True, False), (True, True)])
        br, _ = browser_for(world)
        with self.assertRaises(std_catalog.CatalogError) as ctx:
            br.get(BASE + "/a", "heading-primary")
        msg = str(ctx.exception)
        for name in ("background", "visible", "visible-fresh", "visible-fresh-human"):
            self.assertIn(name, msg)
        self.assertEqual([e["ok"] for e in br.log], [False] * 4)

    def test_human_window_waits_until_the_owner_clears_the_check(self):
        world = World(blocked_modes=[(False, False), (True, False), (True, True)], clears_after=3)
        br, clock = browser_for(world)
        _, attempt = br.get(BASE + "/a", "heading-primary")
        self.assertEqual(attempt, "visible-fresh-human")
        self.assertIn(std_common.load_config()["poll_s"], clock.sleeps)

    def test_page_without_its_marker_fails_the_attempt(self):
        world = World(pages={"/broken": "<html><body>error</body></html>"})
        br, _ = browser_for(world)
        with self.assertRaisesRegex(std_catalog.CatalogError, "marker"):
            br.get(BASE + "/broken", "heading-primary")

    def test_polite_delay_between_pages_only(self):
        world = World()
        br, clock = browser_for(world)
        br.get(BASE + "/a", "heading-primary")
        delay = std_common.load_config()["page_delay_s"]
        settle = std_common.load_config()["attempts"][0]["settle_s"]
        self.assertEqual(clock.sleeps, [settle])  # the first page does not wait
        before = len(clock.sleeps)
        br.get(BASE + "/b", "heading-primary")
        self.assertEqual(clock.sleeps[before], delay)


class HelperTests(unittest.TestCase):
    def setUp(self):
        self.cfg = std_common.load_config()
        self.p = self.cfg["providers"]["csa"]

    def test_host_check(self):
        std_catalog._check_host(BASE + "/fr/store/product/X/", self.p)
        for bad in ("http://store.csastandards.org/x", "https://evil.example.org/x"):
            with self.assertRaises(std_catalog.RefusalError):
                std_catalog._check_host(bad, self.p)

    def test_pick_prefers_the_report_language_and_never_a_course(self):
        cards = std_csa.parse_search(SEARCH, BASE + "/s", self.p)
        wanted = std_csa.normalize("CSA Z999", self.p)
        self.assertTrue(std_catalog.pick(cards, wanted, "fr")["french"])
        self.assertFalse(std_catalog.pick(cards, wanted, "en")["french"])
        self.assertIsNone(std_catalog.pick(cards, std_csa.normalize("CSA Z111", self.p), "fr"))

    def test_fetch_by_designation_goes_through_search(self):
        world = World()
        br, _ = browser_for(world)
        rec = std_catalog.fetch_record(br, std_csa, self.p, "CSA Z999:F24", "fr", self.cfg)
        self.assertEqual(rec["key"], "csa2024z999")
        self.assertIn("search-results", world.visits[0][0])
        self.assertEqual(rec["attempt"], "background")

    def test_fetch_refuses_a_text_that_is_not_a_designation(self):
        br, _ = browser_for(World())
        with self.assertRaises(std_catalog.RefusalError):
            std_catalog.fetch_record(br, std_csa, self.p, "machines", "fr", self.cfg)

    def test_related_is_bounded_and_survives_a_bad_page(self):
        world = World(pages={"Z997": "<html><body>no heading-primary here</body></html>".replace(
            "heading-primary", "x")})
        br, _ = browser_for(world)
        start = std_csa.parse_product(PRODUCT, BASE + "/fr/store/product/CSA_Z999%3A24/", self.p)
        start["url"] = BASE + "/start"
        one = std_catalog.related_records(br, std_csa, self.p, start, depth=1, limit=1)
        self.assertEqual(len(one), 1)  # the page budget is respected
        br2, _ = browser_for(world)
        recs = std_catalog.related_records(br2, std_csa, self.p, start, depth=1, limit=5)
        self.assertEqual(recs[0]["key"], "csa2024z999")
        self.assertIn("error", recs[1])  # the broken page is recorded, not raised
        self.assertEqual(len(recs), 2)  # depth 1: the related of related are not read

    def test_save_dry_run_writes_nothing_and_a_bad_key_is_refused(self):
        rec = std_csa.parse_product(PRODUCT, BASE + "/p", self.p)
        with tempfile.TemporaryDirectory() as tmp:
            path = std_catalog.save(dict(rec), tmp, "2026-12-10", dry_run=True)
            self.assertFalse(Path(path).exists())
            path = std_catalog.save(dict(rec), tmp, "2026-12-10", dry_run=False)
            self.assertEqual(json.loads(Path(path).read_text(encoding="utf-8"))["retrieved"],
                             "2026-12-10")
            bad = dict(rec, key="../x")
            with self.assertRaises(ValueError):
                std_catalog.save(bad, tmp, "2026-12-10", dry_run=False)


class IngestTests(unittest.TestCase):
    def _run(self, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = std_catalog.main(argv)
        return code, json.loads(buf.getvalue())

    def test_page_saved_as_a_json_string_is_decoded(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp) / "page.html"
            saved.write_text(json.dumps(PRODUCT), encoding="utf-8")
            self.assertEqual(std_catalog.read_saved_page(saved), PRODUCT)
            code, rep = self._run(["ingest", str(saved), "--url", BASE + "/fr/store/product/Z/",
                                   "--out-dir", tmp, "--date", "2026-12-10"])
            self.assertEqual(code, 0)
            self.assertEqual(rep["record"]["attempt"], "manual")
            self.assertTrue((Path(tmp) / "csa2024z999.json").exists())

    def test_ingest_refuses_a_foreign_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp) / "page.html"
            saved.write_text(PRODUCT, encoding="utf-8")
            code, rep = self._run(["ingest", str(saved), "--url", "https://evil.example.org/p",
                                   "--out-dir", tmp])
            self.assertEqual(code, 2)
            self.assertIn("refused", rep)

    def test_ingest_of_a_block_page_fails_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp) / "page.html"
            saved.write_text(BLOCK, encoding="utf-8")
            code, rep = self._run(["ingest", str(saved), "--url", BASE + "/p", "--out-dir", tmp])
            self.assertEqual(code, 1)
            self.assertEqual(list(Path(tmp).glob("*.json")), [])

    def test_unknown_provider_is_a_refusal(self):
        code, rep = self._run(["--provider", "iso", "search", "x"])
        self.assertEqual(code, 2)

    def test_related_depth_and_max_zero_are_not_replaced_by_the_defaults(self):
        # Spec-vs-code finding C2: `args.depth or default` turned an explicit 0 into 1
        # (and `--max 0` into 12), so a caller asking to read nothing read the defaults.
        calls = []

        class _Browser:
            level = 0
            log: list = []

            def __init__(self, cfg):
                pass

            def close(self):
                pass

        def fake_related(browser, adapter, pcfg, start, depth, limit):
            calls.append((depth, limit))
            return []

        with tempfile.TemporaryDirectory() as tmp:
            rec = std_csa.parse_product(PRODUCT, BASE + "/fr/store/product/Z/",
                                        std_common.load_config()["providers"]["csa"])
            start = Path(tmp) / "start.json"
            start.write_text(json.dumps(rec), encoding="utf-8")
            with mock.patch.object(std_catalog, "Browser", _Browser), \
                    mock.patch.object(std_catalog, "related_records", fake_related):
                code, _ = self._run(["related", str(start), "--out-dir", tmp, "--depth", "0",
                                     "--max", "0", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual(calls, [(0, 0)])


if __name__ == "__main__":
    unittest.main()
