# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-22

"""
test_html_format.py - offline tests for html_format.py and its three seams
(plan 4, spec D-U8).

Proves: the formatter moves ONLY whitespace (parsed text, every link and
every raw attribute byte identical - proven by the token reduction and by
an independent dom_view, never by string comparison of the whole);
determinism and idempotence; the wordpress profile's no-blank-line policy
and the generic one's blank lines; inline elements never split; malformed
HTML and unknown profiles are named refusals (R8), never best-effort
rewrites; the escaped canary survives byte-identical (R35 task 7: no
entity is unescaped, no attribute value altered). Render-exit tests: both
modes' split blocks leave render_entry formatted, the RAW profile
reproduces the condensed bytes, and the D2 phq refusal still fires
(keep both spellings honest). Drift-classification tests pin plan 4's
design call through the FULL CLI: the first reformat push (formatted
planned block against a baseline hashed from the old condensed render)
PASSES the gate, writes, and migrates the baseline on the verified
read-back - while a real hand edit (one added element) still refuses with
exit 2 and zero PUTs (the refusal unweakened). The fixture guards make the
two cases observably different: is_formatting_only is True for the
reformat pair and False for the hand-edit pair, asserted next to the
behaviour. Preview: dataset-sourced runs carry formatting_only rows on
the scanned keys, all True; the migration report shape stays byte-frozen.
"""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import _fixtures  # noqa: F401  (sys.path bootstrap)
from _fixtures import make_data_dir, settings as _settings, implication as _impl_cihr
from test_dataset import write_dataset

import dataset
import html_format
import preview
import push_wp
import render
import wp_errors
import yaml

# Condensed fixtures shaped like today's render.py output (task 1).
CONDENSED_TABLE = (
    "<table><thead><tr><th>N<sup>o</sup></th><th>Étudiant</th></tr></thead>"
    "<tbody>"
    "<tr><td>1</td><td><strong>Zototem Kanédabara</strong>, Ph. D.</td></tr>"
    "<tr><td>2</td><td>Alain Fictif</td></tr>"
    "</tbody></table>"
)
CONDENSED_UL = (
    "<ul><li><strong>Prix Fictif Epsilon</strong> — Organisation Fictive Zeta"
    " (01/2021)</li>"
    "<li><strong>Autre Prix</strong> — Autre Organisation</li></ul>"
)
CONDENSED_GRANT = (
    "<p><strong>Projet fictif A</strong><br>"
    "Organisme Fictif — Programme Fictif (janv. 2024 – janv. 2026, 100 000 $)<br>"
    "Compétitif · Rôle : Chercheur principal · Statut : Obtenu</p>"
)
H4_PLUS_LIST = "<h4>Comités</h4>\n" + CONDENSED_UL


class TestSeparation(unittest.TestCase):
    # Task 1, D-U8.1 primary rule: one entry per line, titles on their own.

    def test_one_row_per_line(self):
        out = html_format.format_html(CONDENSED_TABLE, "wordpress")
        self.assertIn("\n  <tbody>\n    <tr>\n      <td>1</td>\n", out)
        self.assertIn("<td><strong>Zototem Kanédabara</strong>, Ph. D.</td>", out)
        self.assertIn("</tr>\n    <tr>\n", out)          # rows never share a line

    def test_one_item_per_line(self):
        out = html_format.format_html(CONDENSED_UL, "wordpress")
        lines = [line.strip() for line in out.splitlines()]
        self.assertEqual(lines.count("<ul>"), 1)
        self.assertEqual(sum(1 for l in lines if l.startswith("<li>")), 2)

    def test_heading_and_list_on_own_lines(self):
        out = html_format.format_html(H4_PLUS_LIST, "wordpress")
        self.assertEqual(out.splitlines()[0], "<h4>Comités</h4>")
        self.assertEqual(out.splitlines()[1], "<ul>")

    def test_nesting_indent_secondary_two_spaces(self):
        out = html_format.format_html(CONDENSED_TABLE, "wordpress")
        depths = {}
        for line in out.splitlines():
            stripped = line.lstrip(" ")
            depths.setdefault(stripped, len(line) - len(stripped))
        self.assertEqual(depths["<tbody>"], 2)
        self.assertEqual(depths["<tr>"], 4)
        self.assertEqual(depths["<td>2</td>"], 6)

    def test_inline_elements_never_split(self):
        out = html_format.format_html(CONDENSED_GRANT, "wordpress")
        self.assertEqual(out.splitlines(), [CONDENSED_GRANT])   # br stays inline
        table_out = html_format.format_html(CONDENSED_TABLE, "wordpress")
        self.assertIn("<td><strong>Zototem Kanédabara</strong>, Ph. D.</td>",
                      table_out)                                # a whole line, not broken

    def test_no_trailing_whitespace_final_newline(self):
        out = html_format.format_html(H4_PLUS_LIST, "wordpress")
        self.assertTrue(out.endswith("\n"))
        for line in out.splitlines():
            self.assertEqual(line, line.rstrip())

    def test_attributes_fixed_order(self):
        out = html_format.format_html('<a href="https://x.example" class="c">lien</a>',
                                       "wordpress")
        self.assertEqual(out, '<a class="c" href="https://x.example">lien</a>\n')


class TestEquivalence(unittest.TestCase):
    # Task 1: DOM-equivalence proof, parsed - never string-compared.

    FIXTURES = (CONDENSED_TABLE, CONDENSED_UL, CONDENSED_GRANT, H4_PLUS_LIST)

    def test_formatter_output_is_formatting_only_of_itself(self):
        for fixture in self.FIXTURES:
            for profile in ("wordpress", "generic"):
                out = html_format.format_html(fixture, profile)
                self.assertTrue(html_format.is_formatting_only(fixture, out),
                                "%s/%s" % (profile, fixture[:24]))

    def test_same_parsed_text_and_same_links(self):
        fixture = ('<p><strong>A</strong> <a href="https://example.org/x">lien</a></p>'
                   '<ul><li>un</li><li>deux</li></ul>')
        out = html_format.format_html(fixture, "wordpress")
        self.assertEqual(html_format.dom_view(fixture), html_format.dom_view(out))
        self.assertEqual(html_format.dom_view(out)["links"],
                         ['href="https://example.org/x"'])

    def test_link_space_between_strong_and_a_survives(self):
        # D12 shape: '</strong> <a href=...' - the space between two INLINE
        # siblings is load-bearing (it renders), so equivalence keeps it and
        # removing it would NOT be classified as formatting.
        with_space = '<li><strong>T</strong> <a href="u">lien</a></li>'
        no_space = '<li><strong>T</strong><a href="u">lien</a></li>'
        out = html_format.format_html(with_space, "wordpress")
        self.assertIn("</strong> <a", out)
        self.assertFalse(html_format.is_formatting_only(with_space, no_space))

    def test_real_edit_observable_against_formatter_move(self):
        out = html_format.format_html(CONDENSED_UL, "wordpress")
        edited = CONDENSED_UL.replace("Autre Prix", "Autre Prix B")
        self.assertTrue(html_format.is_formatting_only(CONDENSED_UL, out))
        self.assertFalse(html_format.is_formatting_only(CONDENSED_UL, edited))


class TestWhitespaceEdges(unittest.TestCase):
    # R35 round-1 hardening: the reducer and the formatter strip block-edge
    # whitespace by the SAME rule - these shapes pin both halves, and the
    # mutation sweep below hunts any shape where they disagree.

    def test_inline_run_edges_stripped_and_idempotent(self):
        for fixture in ("<p>a </p>", "<p> a</p>", "<li>a </li>", "<td> a </td>",
                        "<ul><li>a</li> </ul>", "<ul> <li>a</li></ul>",
                        "<p>a <em>b</em> </p> <ul><li>x</li></ul>"):
            out = html_format.format_html(fixture, "wordpress")
            self.assertTrue(out.endswith("\n"))
            self.assertFalse(out.endswith("\n\n"))
            for line in out.splitlines():
                self.assertEqual(line, line.rstrip())     # no trailing whitespace ever
            self.assertEqual(html_format.format_html(out, "wordpress"), out, fixture)
            self.assertTrue(html_format.is_formatting_only(fixture, out), fixture)

    def test_interior_inline_space_untouched(self):
        out = html_format.format_html("<p>a  b</p>", "wordpress")   # interior double space
        self.assertEqual(out, "<p>a b</p>\n")                      # collapsed (renders one)
        self.assertTrue(html_format.is_formatting_only("<p>a  b</p>", "<p>a b</p>"))
        self.assertFalse(html_format.is_formatting_only("<p>ab</p>", "<p>a b</p>"))

    def test_nbsp_is_a_character_never_whitespace(self):
        # U+00A0 renders (a French "1\u00a0000 $" keeps its unbreakable
        # space): the formatter must neither collapse it into a plain
        # space nor strip it at an edge, and the classifier must not treat
        # it as moved whitespace.
        nbsp = "\u00a0"
        fixture = "<p>montant\u00a0: 1%s000 %s</p>" % (nbsp, "$")
        out = html_format.format_html(fixture, "wordpress")
        self.assertIn("1\u00a0000", out)
        self.assertTrue(html_format.is_formatting_only(fixture, out))
        # and an nbsp ADDED by hand is a content change, not formatting:
        self.assertFalse(html_format.is_formatting_only(
            "<p>a b</p>", "<p>a\u00a0b</p>"))
        # an nbsp-only block is not an empty block:
        self.assertTrue(html_format.is_formatting_only(
            "<p>\u00a0</p>", html_format.format_html("<p>\u00a0</p>", "wordpress")))

    def test_self_closing_slash_preserved(self):
        # R35 round 2: <br/> is re-emitted <br/>, never silently rewritten
        # to <br> - the formatter moves whitespace, not syntax.
        self.assertEqual(html_format.format_html("<p>a<br/>b</p>", "wordpress"),
                         "<p>a<br/>b</p>\n")
        self.assertEqual(html_format.format_html("<hr/>", "wordpress"), "<hr/>\n")
        # and the pair stays classified equivalent the other way too (same DOM):
        self.assertTrue(html_format.is_formatting_only("<p>a<br/>b</p>",
                                                      "<p>a<br />b</p>"))

    def test_comment_sibling_is_a_boundary(self):
        fixture = "<ul><li>a</li><!-- keep --></ul>"
        out = html_format.format_html(fixture, "wordpress")
        self.assertEqual(out.splitlines(), ["<ul>", "  <li>a</li>", "  <!-- keep -->", "</ul>"])
        self.assertTrue(html_format.is_formatting_only(fixture, out))

    def test_mutation_sweep_equivalence_holds(self):
        # brute force: insert whitespace at EVERY gap of a realistic block,
        # the formatter must still classify the pair as formatting-only -
        # a disagreement between formatter and reducer shows up as a False
        # here (this sweep found the edge-strip asymmetry, R35 round 1).
        base = ("<h4>Comit&eacute;s</h4>\n<table><thead><tr><th>N</th></tr></thead>"
                "<tbody><tr><td><strong>Un</strong> <a href='u'>lien</a></td>"
                "<td>deux</td></tr></tbody></table>"
                "<p>a<br>b</p><ul><li>x</li><li>y</li></ul>")
        gaps = [i for i in range(len(base) + 1) if not (i and base[i - 1] == "\n")]
        self.assertGreater(len(gaps), 150)
        failures = []
        for gap in gaps:
            mutated = base[:gap] + "\n" + base[gap:]
            try:
                out = html_format.format_html(mutated, "wordpress")
            except html_format.HtmlFormatError:
                continue      # a refusal is a stated outcome, never a silent rewrite
            if not html_format.is_formatting_only(mutated, out):
                failures.append(gap)
            if html_format.format_html(out, "wordpress") != out:
                failures.append(("idempotence", gap))
        self.assertEqual(failures, [])


class TestProfiles(unittest.TestCase):
    def test_idempotent_both_profiles(self):
        for fixture in (CONDENSED_TABLE, H4_PLUS_LIST):
            for profile in ("wordpress", "generic"):
                once = html_format.format_html(fixture, profile)
                self.assertEqual(html_format.format_html(once, profile), once)

    def test_wordpress_profile_has_no_blank_line(self):
        out = html_format.format_html(H4_PLUS_LIST, "wordpress")
        self.assertNotIn("\n\n", out)

    def test_generic_profile_separates_top_level_blocks(self):
        out = html_format.format_html(H4_PLUS_LIST, "generic")
        self.assertIn("</h4>\n\n<ul>", out)

    def test_raw_profile_is_the_identity(self):
        self.assertEqual(html_format.format_html(CONDENSED_UL, html_format.RAW),
                         CONDENSED_UL)

    def test_empty_block_stays_empty(self):
        self.assertEqual(html_format.format_html("", "wordpress"), "")
        self.assertEqual(html_format.format_html("   \n ", "wordpress"), "")

    def test_default_profile_reads_config(self):
        self.assertEqual(html_format.default_profile(), "wordpress")


class TestRefusals(unittest.TestCase):
    # R8 + R20 failure paths: named, never best-effort.

    def test_unknown_profile_refused_naming_alternatives(self):
        with self.assertRaises(html_format.HtmlFormatError) as ctx:
            html_format.format_html("<p>a</p>", "svg")
        msg = str(ctx.exception)
        self.assertIn("svg", msg)
        for known in ("generic", "wordpress", "raw"):
            self.assertIn(known, msg)

    def test_htmlformat_error_is_a_wp_refusal(self):
        self.assertTrue(issubclass(html_format.HtmlFormatError, wp_errors.WpRefusal))

    def test_malformed_html_refused_not_rewritten(self):
        for bad in ("<p>oops", "<ul><li>a</ul>", "<!-- unclosed",
                    "</p>", "<p></div>", '<a href="x>y</a>',      # unterminated quote
                    '<a "x href="y">',                       # stray-quote shape
                    "<pre>x</pre>"):
            with self.assertRaises(html_format.HtmlFormatError):
                html_format.format_html(bad, "wordpress")

    def test_inline_after_block_refused(self):
        # a parent mixing a block child with inline/text content AFTER it
        # cannot be re-emitted on lines without changing what shows.
        with self.assertRaises(html_format.HtmlFormatError):
            html_format.format_html("<p>x<hr>y</p>", "wordpress")


class TestEscapedCanary(unittest.TestCase):
    # R35 (task 7): the formatter never unescapes entities nor alters an
    # attribute value - the canary's bytes survive verbatim.

    CANARY_HTML = ('<p>double dash -- and &amp; &#8212; &quot;quotes&quot;'
                   ' <a href="https://example.org/?a=1&amp;b=2" title="-- x --">'
                   'lien</a></p>')

    def test_entity_spellings_byte_identical(self):
        out = html_format.format_html(self.CANARY_HTML, "wordpress")
        for fragment in ("&amp;", "&#8212;", "&quot;", "href=\"https://example.org/?a=1&amp;b=2\""):
            self.assertIn(fragment, out)

    def test_no_new_tags_no_dropped_tags(self):
        out = html_format.format_html(self.CANARY_HTML, "wordpress")
        self.assertEqual(out.count("<"), self.CANARY_HTML.count("<"))
        self.assertEqual(out.count(">"), self.CANARY_HTML.count(">"))

    def test_script_payload_stays_inert_text(self):
        tricky = "<p>&lt;script&gt;alert(1)&lt;/script&gt;</p>"
        out = html_format.format_html(tricky, "wordpress")
        self.assertNotIn("<script>", out)          # never unescaped into live markup
        self.assertIn("&lt;script&gt;", out)       # bytes kept as written


# ----------------------------------------------------- the render_entry seam


class TestRenderExit(unittest.TestCase):
    # D-U8.2: the format applies at the single exit point, both modes.

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data = Path(make_data_dir(self._tmp.name, {}))
        (self.data / "config").mkdir(exist_ok=True)
        self.settings = _settings(ref_year=2026, window=6, label="Six annees")
        self.cihr = {"implications": [_impl_cihr(debut="2024/1", fin="2025/6")]}
        write_dataset(self.data, {"implications": [{
            "id": "i-1", "categorie": "comite", "nom": "Comité Fictif Alpha",
            "role": "Membre", "organisation": "", "debut": "2024-01",
            "fin": "2025-06", "description": ""}]})

    def _entry(self, source=None):
        e = {"cv_path": "implications", "page_id": 102, "mode": "split",
             "renderer": "implications", "recent_marker": "imp-r",
             "history_marker": "imp-h"}
        if source:
            e["source"] = source
        return e

    def test_cv_mode_formats_at_exit(self):
        recent, history, _notes = render.render_entry(
            self._entry(), self.cihr, self.data, self.settings)
        condensed_r, condensed_h, _ = render.render_entry(
            self._entry(), self.cihr, self.data, self.settings,
            format_profile=html_format.RAW)
        self.assertNotEqual(recent, condensed_r)        # the seam did something
        self.assertEqual(recent,
                         html_format.format_html(condensed_r, "wordpress"))
        self.assertTrue(html_format.is_formatting_only(condensed_r, recent))
        self.assertEqual(history, condensed_h)          # still empty: stays empty

    def test_dataset_mode_formats_at_exit(self):
        data = dict(self.cihr, _datasets=dataset.load_dataset(self.data))
        recent, _history, _notes = render.render_entry(
            self._entry("dataset"), data, self.data, self.settings)
        condensed, _, _ = render.render_entry(
            self._entry("dataset"), data, self.data, self.settings,
            format_profile=html_format.RAW)
        self.assertNotEqual(recent, condensed)
        self.assertTrue(html_format.is_formatting_only(condensed, recent))

    def test_modes_stay_equivalent_through_the_formatter(self):
        # both sources render the SAME formatted bytes (the plan-2
        # equivalence, now at the formatted level - test_dataset_mode
        # re-runs its own; this guards the seam itself).
        data = dict(self.cihr, _datasets=dataset.load_dataset(self.data))
        a, _, _ = render.render_entry(self._entry(), self.cihr, self.data, self.settings)
        b, _, _ = render.render_entry(self._entry("dataset"), data, self.data, self.settings)
        self.assertEqual(a, b)

    def test_d2_phq_refusal_survives_the_seam(self):
        # keep both spellings honest (validate_mapping and render_entry):
        # the render_entry site must still refuse phq-from-CV.
        with self.assertRaises(wp_errors.WpRefusal) as ctx:
            render.render_entry({"cv_path": "etudiants", "page_id": 105,
                                 "mode": "split", "renderer": "phq",
                                 "recent_marker": "p-r", "history_marker": "p-h"},
                                {}, self.data, self.settings)
        self.assertIn("ThesisTracker", str(ctx.exception))


# -------------------------------------------- the drift-gate design call


UPDATE_MAPPING_YAML = (
    "site: https://portfolio.example.org/researcher\n"
    "ref_year: 2026\nrecent_window: 6\n"
    'recent_label: "{window} dernieres annees"\n'
    "excluded_funding_statuses: []\n"
    "entries:\n"
    "  - cv_path: implications\n    page_id: 102\n    mode: split\n"
    "    renderer: implications\n    source: dataset\n"
    "    recent_marker: imp-r\n    history_marker: imp-h\n"
)


def _impl_record(rid, nom="Comite Fictif Visible", **over):
    rec = {"id": rid, "categorie": "comite", "nom": nom, "role": "Membre",
           "organisation": "O", "debut": "2024-01", "fin": "2025-06"}
    rec.update(over)
    return rec


class TestDriftClassification(unittest.TestCase):
    """Plan 4's design call, through the full CLI, BOTH directions pinned.

    A baseline established before the formatter (condensed hash) meets a
    planned formatted block: that passes the gate as a reformat and the
    verified write migrates it. A real hand edit still refuses, zero PUTs.
    The fixture guard (is_formatting_only asserted True / False next to the
    behavioural claim) makes the two cases observably different, per the
    session lesson that agreement tests must carry a disagreement fixture.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.t = ["--today", "2026-06-01"]

    def _env(self):
        data = make_data_dir(self._tmp.name, {})
        (data / "config").mkdir(exist_ok=True)
        (data / "config" / "mapping.yaml").write_text(UPDATE_MAPPING_YAML, encoding="utf-8")
        (data / "cihr.json").write_text(json.dumps({}), encoding="utf-8")
        write_dataset(data, {"implications": [_impl_record("imp-1")]})
        return Path(data)

    def _condensed(self, data):
        settings = render.load_render_settings(
            yaml.safe_load((data / "config" / "mapping.yaml").read_text(encoding="utf-8")),
            "mapping.yaml")
        entry = {"cv_path": "implications", "page_id": 102, "mode": "split",
                 "renderer": "implications", "source": "dataset",
                 "recent_marker": "imp-r", "history_marker": "imp-h"}
        recent, history, _ = render.render_entry(
            entry, {"_datasets": dataset.load_dataset(data)}, data, settings,
            format_profile=html_format.RAW)
        return recent, history

    def _page_with(self, recent_condensed):
        return ("<!-- cvsync:imp-r -->\n%s\n<!-- /cvsync:imp-r -->"
                "<!-- cvsync:imp-h -->\n\n<!-- /cvsync:imp-h -->" % recent_condensed)

    def _pre_plan4_state(self, recent_condensed):
        state = {"imp-r": {"hash": dataset.block_hash(recent_condensed),
                           "pushed_on": "2026-05-01"},
                 "imp-h": {"hash": dataset.block_hash(""), "pushed_on": "2026-05-01"}}
        return state

    def _run(self, data, client, extra=()):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = push_wp.main(["--data-dir", str(data), "--json"] + self.t
                                + list(extra),
                                environ={}, client_factory=lambda *a: client)
        return code, out.getvalue(), err.getvalue()

    def test_plain_first_reformat_push_needs_no_classification(self):
        # live still byte-equals the condensed baseline: the hash HITS,
        # the gate never fires, and the planned formatted block simply
        # writes and migrates - the wedge plan 4 worried about does NOT
        # arise on an untouched page. (reformats absent by design: the
        # key records gates the classification opened, not writes.)
        data = self._env()
        recent_cond, _ = self._condensed(data)
        dataset.save_state(self._pre_plan4_state(recent_cond), data)
        client = _fixtures.FakeClient(pages={102: self._page_with(recent_cond)})
        code, out, err = self._run(data, client, ("--apply", "--yes"))
        self.assertEqual(code, 0, out + err)
        report = json.loads(out)
        self.assertEqual(report["pages"][0]["status"], "updated")
        self.assertNotIn("reformats", report["pages"][0])
        self.assertTrue(client.puts)
        state_path = Path(data) / "dataset" / "state.json"
        readback_inner = push_wp.block_inner(client.pages[102], "imp-r") or ""
        self.assertEqual(json.loads(state_path.read_text(encoding="utf-8"))["imp-r"]["hash"],
                         dataset.block_hash(readback_inner))

    def test_first_reformat_push_passes_gate_and_migrates_baseline(self):
        # the wedge case, made real: WordPress re-saved the live block
        # (its whitespace moved - D-U8.3 measures exactly this), so the
        # hash MISSES the condensed baseline, while the planned formatted
        # block is parsed-equal to what the site now holds. Without the
        # classification this refuses as drift and every reformat page
        # wedges (the plan-4 design call); with it, the push writes and
        # the read-back migrates the baseline.
        data = self._env()
        recent_cond, _ = self._condensed(data)
        live_resave = recent_cond.replace("<ul>", "<ul>\n")     # WP moved a line
        planned = html_format.format_html(recent_cond, "wordpress")
        # fixture guards: the classifier sees this pair as formatting-only
        # while the hash and the normalized bytes both miss - the exact
        # wedge shape (contrasted with the hand-edit test's False).
        self.assertTrue(html_format.is_formatting_only(live_resave, planned))
        self.assertNotEqual(dataset.block_hash(live_resave),
                            dataset.block_hash(recent_cond))
        self.assertNotEqual(push_wp.normalize_block(live_resave),
                            push_wp.normalize_block(planned))
        dataset.save_state(self._pre_plan4_state(recent_cond), data)
        state_path = Path(data) / "dataset" / "state.json"
        state_before = json.loads(state_path.read_text(encoding="utf-8"))
        client = _fixtures.FakeClient(pages={102: self._page_with(live_resave)})
        code, out, err = self._run(data, client, ("--apply", "--yes"))
        self.assertEqual(code, 0, out + err)                  # the gate let it through
        self.assertTrue(client.puts)                          # and the page was written
        report = json.loads(out)
        self.assertEqual(report["pages"][0]["status"], "updated")
        self.assertEqual(report["drift"]["status"], "baselined")
        reformat = report["pages"][0]["reformats"]            # rows: marker+label only (F9c)
        self.assertEqual([r["marker"] for r in reformat], ["imp-r"])
        self.assertIn("reformat [imp-r]", err)                # shown, not waved through
        self.assertNotIn("Comite Fictif Visible", err.replace(
            "<h4>Comités</h4>", ""))                          # marker-ids only on the line
        self.assertNotIn("live_text", json.dumps(report["pages"][0]["reformats"]))
        block_rows = {b["marker"]: b for b in report["pages"][0]["blocks"]
                      if b.get("marker")}
        self.assertTrue(block_rows["imp-r"]["formatting_only"])
        self.assertNotIn("formatting_only", block_rows["imp-h"])
        # the baseline MIGRATED with the verified write (read-back hashes):
        state_after = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertNotEqual(state_after["imp-r"]["hash"], state_before["imp-r"]["hash"])
        readback_inner = push_wp.block_inner(client.pages[102], "imp-r") or ""
        self.assertEqual(state_after["imp-r"]["hash"], dataset.block_hash(readback_inner))
        self.assertEqual(readback_inner.strip(), planned.strip())
        # and the push kept the old bytes recoverable:
        backups = list((Path(data) / "backups").glob("page-102-*.html"))
        self.assertTrue(backups, "pre-write backup is the rollback (decision 5)")
        self.assertIn(live_resave, max(backups, key=lambda p: p.name)
                      .read_text(encoding="utf-8"))
        # next run: nothing moves any more (the migrated baseline holds).
        client2 = _fixtures.FakeClient(pages={102: client.pages[102]})
        code, out, err = self._run(data, client2, ("--apply", "--yes"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(client2.puts, [])                    # already formatted: no write
        self.assertEqual(json.loads(out)["drift"]["status"], "baselined")

    def test_real_hand_edit_still_refused_zero_puts(self):
        data = self._env()
        recent_cond, _ = self._condensed(data)
        dataset.save_state(self._pre_plan4_state(recent_cond), data)
        edited_page = self._page_with(recent_cond).replace(
            "</ul>\n<!-- /cvsync:imp-r -->",
            "<p>main ajoutee par un humain</p></ul>\n<!-- /cvsync:imp-r -->")
        self.assertNotEqual(edited_page, self._page_with(recent_cond))  # guard: it landed
        planned_fmt = html_format.format_html(recent_cond, "wordpress")
        live_inner = push_wp.block_inner(edited_page, "imp-r") or ""
        # fixture guard, both halves: the SAME live/planned pair the drift
        # gate compares is False here and True in the reformat test - the
        # two cases are observably different at the classifier, not just
        # in behaviour (the lesson plans 1-3 each paid for).
        self.assertFalse(html_format.is_formatting_only(live_inner, planned_fmt))
        self.assertTrue(html_format.is_formatting_only(recent_cond, planned_fmt))
        state_path = Path(data) / "dataset" / "state.json"
        state_before = state_path.read_bytes()
        client = _fixtures.FakeClient(pages={102: edited_page})
        code, out, err = self._run(data, client, ("--apply", "--yes"))
        self.assertEqual(code, 2, out + err)                  # refusal unchanged
        self.assertEqual(client.puts, [])                     # zero PUTs
        report = json.loads(out)
        self.assertEqual(report["drift"]["status"], "drift")
        self.assertEqual(report["pages"][0]["status"], "drift")
        self.assertEqual([d["marker"] for d in report["pages"][0]["drifts"]], ["imp-r"])
        self.assertIn("main ajoutee par un humain", err)      # diff on stderr only
        self.assertNotIn("main ajoutee par un humain", out)   # never the JSON report
        self.assertEqual(state_path.read_bytes(), state_before)  # no migration on refusal

    def test_empty_live_block_is_drift_never_reformat(self):
        # the deliberate hole, closed: a wiped live block against a
        # baseline holding content is a hand deletion, not formatting.
        data = self._env()
        recent_cond, _ = self._condensed(data)
        dataset.save_state(self._pre_plan4_state(recent_cond), data)
        client = _fixtures.FakeClient(pages={102: self._page_with("")})
        code, out, err = self._run(data, client, ("--apply", "--yes"))
        self.assertEqual(code, 2, out + err)
        self.assertEqual(json.loads(out)["pages"][0]["status"], "drift")

    def test_stale_hash_equal_content_is_drift_not_reformat(self):
        # plan 3's other case stays honest: live ALREADY equals what the
        # tool writes but the baseline hash is stale (forged or older) -
        # nothing would move, so the classification declines it and
        # --accept-drift (not the reformat path) re-baselines.
        data = self._env()
        recent_cond, _ = self._condensed(data)
        planned_fmt = html_format.format_html(recent_cond, "wordpress")
        dataset.save_state({"imp-r": {"hash": "f" * 64, "pushed_on": "2026-05-01"},
                            "imp-h": {"hash": dataset.block_hash(""),
                                      "pushed_on": "2026-05-01"}}, data)
        client = _fixtures.FakeClient(pages={102: self._page_with(planned_fmt.rstrip("\n"))})
        code, out, err = self._run(data, client, ("--apply", "--yes"))
        self.assertEqual(code, 2, out + err)                  # drift refusal kept
        report = json.loads(out)
        self.assertEqual(report["pages"][0]["status"], "drift")
        self.assertNotIn("reformats", report["pages"][0])
        client2 = _fixtures.FakeClient(pages={102: client.pages[102]})
        code, out, err = self._run(data, client2, ("--apply", "--yes", "--accept-drift"))
        self.assertEqual(code, 0, out + err)                  # accepted: re-baseline
        self.assertEqual(json.loads(out)["drift"]["status"], "drift_accepted")
        client3 = _fixtures.FakeClient(pages={102: client2.pages[102]})
        code, out, err = self._run(data, client3, ("--apply", "--yes"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out)["drift"]["status"], "baselined")

    def test_ws_only_hand_edit_canonically_reformatted(self):
        # the stated safe direction: whitespace added BY HAND inside a line
        # carries no content - it classifies as a reformat, the push
        # rewrites it to the canonical form, and the pre-write backup
        # holds the hand bytes.
        data = self._env()
        recent_cond, _ = self._condensed(data)
        ws_edit = recent_cond.replace(" — Membre", " —  Membre")   # interior double space
        self.assertNotEqual(ws_edit, recent_cond)                   # guard: the edit landed
        dataset.save_state(self._pre_plan4_state(recent_cond), data)
        client = _fixtures.FakeClient(pages={102: self._page_with(ws_edit)})
        code, out, err = self._run(data, client, ("--apply", "--yes"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out)["pages"][0]["status"], "updated")
        pushed_inner = push_wp.block_inner(client.pages[102], "imp-r") or ""
        self.assertNotIn("—  Membre", pushed_inner)     # canonical single space restored
        backups = list((Path(data) / "backups").glob("page-102-*.html"))
        self.assertIn("—  Membre", max(backups, key=lambda p: p.name)
                      .read_text(encoding="utf-8"))     # the hand bytes are recoverable


# ------------------------------------------------- preview's D-U8.4 report


class TestPreviewFormattingOnly(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.t = ["--today", "2026-06-01"]

    def _run(self, data):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = preview.main(["--data-dir", str(data), "--json"] + self.t,
                                environ={})
        return code, out.getvalue(), err.getvalue()

    def test_dataset_preview_reports_formatting_only_all_true(self):
        data = self._env()
        code, out, err = self._run(data)
        self.assertEqual(code, 0, out + err)
        report = json.loads(out)
        flags = report["formatting_only"]
        self.assertIn("102 [implications:recent]", flags)
        self.assertTrue(all(flags.values()),
                        "the preview's own condensed twin must classify its "
                        "formatted block as formatting-only (task 4's test)")

    def test_migration_preview_shape_untouched(self):
        # the cv-only report keeps its pre-plan-4 shape (byte-frozen
        # migration acceptance: no D-U8 key rides a migration run).
        data = self._cv_env()
        code, out, err = self._run(data)
        self.assertEqual(code, 0, out + err)
        report = json.loads(out)
        self.assertNotIn("formatting_only", report)
        self.assertNotIn("scan", report)
        self.assertNotIn("consent_signal", report)

    # env helpers (dataset + cv-only), mirroring plan 3's update-mode ones.
    def _env(self):
        data = make_data_dir(self._tmp.name, {})
        (data / "config").mkdir(exist_ok=True)
        (data / "config" / "mapping.yaml").write_text(UPDATE_MAPPING_YAML, encoding="utf-8")
        (data / "cihr.json").write_text(json.dumps({}), encoding="utf-8")
        write_dataset(data, {"implications": [_impl_record("imp-1")]})
        return Path(data)

    def _cv_env(self):
        data = make_data_dir(self._tmp.name, {})
        (data / "config").mkdir(exist_ok=True)
        (data / "config" / "mapping.yaml").write_text(
            UPDATE_MAPPING_YAML.replace("    source: dataset\n", ""), encoding="utf-8")
        (data / "cihr.json").write_text(
            json.dumps({"implications": [_impl_cihr()]}), encoding="utf-8")
        return Path(data)


if __name__ == "__main__":
    unittest.main()