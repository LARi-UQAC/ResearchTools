# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-10-02

"""
test_push_wp.py - offline tests for push_wp.py.

Proves: raw-content-only reads (D8), the gate and both pre-flight refusals
run before any network call (D6), one GET+PUT+GET per page in a dry run
(an extra GET re-checks modified_gmt right before a real --apply write,
Q6), every write outcome run_push must distinguish (dropped write,
timeout-after-write, HTTP error), validate_mapping's refusals (now owned
by render.py and re-exported here, R2), and that no secret ever reaches
stdout/stderr.
"""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import _fixtures  # noqa: F401
from _fixtures import SCRIPTS, make_data_dir, grant

import wp_config
import wp_errors
import push_wp
import preview
import dataset
import yaml
from test_dataset import write_dataset


def _write_mapping(data_dir, entries, extra=None):
    mapping = {
        "site": "https://portfolio.example.org/researcher",
        "ref_year": 2026,
        "recent_window": 6,
        "recent_label": "Six dernières années",
        "excluded_funding_statuses": [],
        "entries": entries,
    }
    if extra:
        mapping.update(extra)
    (data_dir / "config").mkdir(exist_ok=True)
    import yaml

    (data_dir / "config" / "mapping.yaml").write_text(yaml.safe_dump(mapping), encoding="utf-8")
    return mapping


def _write_cv(data_dir, data):
    (data_dir / "cihr.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _one_financement_entry(page_id=201):
    return {
        "cv_path": "financement",
        "page_id": page_id,
        "mode": "split",
        "renderer": "financement",
        "recent_marker": "fin-r",
        "history_marker": "fin-h",
    }


class TestReplaceBetweenMarkers(unittest.TestCase):
    def test_missing_marker_fails_naming_it(self):
        with self.assertRaises(wp_errors.WpSyncError) as ctx:
            push_wp.replace_between_markers("<p>no markers here</p>", "fin-r", "<p>new</p>")
        self.assertIn("fin-r", str(ctx.exception))

    def test_duplicate_marker_pair_fails(self):
        content = (
            "<!-- cvsync:fin-r -->a<!-- /cvsync:fin-r -->"
            "<!-- cvsync:fin-r -->b<!-- /cvsync:fin-r -->"
        )
        with self.assertRaises(wp_errors.WpSyncError) as ctx:
            push_wp.replace_between_markers(content, "fin-r", "<p>new</p>")
        self.assertIn("fin-r", str(ctx.exception))

    def test_single_pair_replaced(self):
        content = "<!-- cvsync:fin-r -->old<!-- /cvsync:fin-r -->"
        result = push_wp.replace_between_markers(content, "fin-r", "new")
        self.assertIn("new", result)
        self.assertNotIn("old", result)

    def test_backslash_in_block_not_read_as_regex_template(self):
        # PR #50 review, H1 (2026-10-15): a backslash in rendered CV data must
        # never be read as a re.sub replacement escape (\n, \1, ...) or raise
        # re.error - the block is literal text, not a regex template.
        content = "<!-- cvsync:fin-r -->old<!-- /cvsync:fin-r -->"
        block = r"C:\new\path and \1 and \g<0>"
        result = push_wp.replace_between_markers(content, "fin-r", block)
        self.assertIn(block, result)

    def test_backreference_group_in_block_left_literal(self):
        content = "<!-- cvsync:fin-r -->old<!-- /cvsync:fin-r -->"
        block = "<p>\\g<1> Montant : 100 000 $</p>"
        result = push_wp.replace_between_markers(content, "fin-r", block)
        self.assertIn(block, result)


class TestValidateMapping(unittest.TestCase):
    def test_empty_entries_refused(self):
        with self.assertRaises(wp_errors.WpRefusal):
            push_wp.validate_mapping({"entries": []})

    def test_non_list_entries_refused_not_attributeerror(self):
        with self.assertRaises(wp_errors.WpRefusal):
            push_wp.validate_mapping({"entries": "not-a-list"})

    def test_scalar_entry_refused_not_attributeerror(self):
        with self.assertRaises(wp_errors.WpRefusal):
            push_wp.validate_mapping({"entries": ["not-a-dict"]})

    def test_missing_key_for_mode_refused(self):
        entry = {"cv_path": "financement", "page_id": 1, "mode": "split", "renderer": "financement"}
        with self.assertRaises(wp_errors.WpRefusal):
            push_wp.validate_mapping({"entries": [entry]})

    def test_page_id_not_int_refused(self):
        with self.assertRaises(wp_errors.WpRefusal):
            push_wp.validate_mapping({"entries": [{"cv_path": "x", "page_id": "1", "mode": "markers", "marker": "m"}]})

    def test_unknown_mode_refused(self):
        with self.assertRaises(wp_errors.WpRefusal):
            push_wp.validate_mapping({"entries": [{"cv_path": "x", "page_id": 1, "mode": "bogus"}]})

    def test_renderer_phq_refused(self):
        entry = dict(_one_financement_entry(), renderer="phq")
        with self.assertRaises(wp_errors.WpRefusal) as ctx:
            push_wp.validate_mapping({"entries": [entry]})
        self.assertIn("phq", str(ctx.exception))

    def test_renderer_outside_phase1_refused(self):
        entry = dict(_one_financement_entry(), renderer="bogus")
        with self.assertRaises(wp_errors.WpRefusal):
            push_wp.validate_mapping({"entries": [entry]})

    def test_duplicate_page_marker_pair_refused(self):
        a = {"cv_path": "x", "page_id": 1, "mode": "markers", "marker": "m"}
        b = {"cv_path": "y", "page_id": 1, "mode": "markers", "marker": "m"}
        with self.assertRaises(wp_errors.WpRefusal):
            push_wp.validate_mapping({"entries": [a, b]})

    def test_replace_page_shared_refused(self):
        a = {"cv_path": "x", "page_id": 1, "mode": "replace"}
        b = {"cv_path": "y", "page_id": 1, "mode": "markers", "marker": "m"}
        with self.assertRaises(wp_errors.WpRefusal):
            push_wp.validate_mapping({"entries": [a, b]})

    def test_public_path_must_start_with_slash(self):
        entry = dict(_one_financement_entry(), public_path="no-slash")
        with self.assertRaises(wp_errors.WpRefusal):
            push_wp.validate_mapping({"entries": [entry]})

    def test_valid_mapping_accepted(self):
        push_wp.validate_mapping({"entries": [_one_financement_entry()]})


def _settings(**overrides):
    import render

    kwargs = dict(ref_year=2026, window=6, recent_label="x", excluded_funding_statuses=())
    kwargs.update(overrides)
    return render.RenderSettings(**kwargs)


class TestSectionSize(unittest.TestCase):
    def test_list_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            size = push_wp.section_size({"financement": [grant(), grant()]}, _one_financement_entry(), data_dir, _settings())
        self.assertEqual(size, 2)

    def test_empty_list_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            size = push_wp.section_size({"financement": []}, _one_financement_entry(), data_dir, _settings())
        self.assertEqual(size, 0)

    def test_split_entry_emptied_by_status_filter_counts_as_empty(self):
        # M1 (PR #50 review): a raw, non-empty section that the
        # excluded_funding_statuses filter reduces to nothing must count
        # as empty, or the guard never catches it and the live page is
        # overwritten with a "Cumul : 0 subventions" block.
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            data = {"financement": [grant(statut="Refuse")]}
            size = push_wp.section_size(
                data, _one_financement_entry(), data_dir, _settings(excluded_funding_statuses=("Refuse",))
            )
        self.assertEqual(size, 0)

    def test_split_entry_emptied_by_exclusions_yaml_counts_as_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(
                tmp, {"config/exclusions.yaml": "financement:\n  - Projet fictif A\n"}
            )
            data = {"financement": [grant()]}
            size = push_wp.section_size(data, _one_financement_entry(), data_dir, _settings())
        self.assertEqual(size, 0)

    def test_split_entry_filter_does_not_affect_markers_mode(self):
        # The exclusion/status pipeline is split-only; a markers entry's
        # raw record count is unaffected by it.
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            entry = {"cv_path": "cv.notes", "page_id": 1, "mode": "markers", "marker": "m"}
            size = push_wp.section_size({"cv": {"notes": "x"}}, entry, data_dir, _settings())
        self.assertEqual(size, 1)


class TestPlanPagesMissingPath(unittest.TestCase):
    """M4 (PR #50 review): a markers/replace cv_path absent from the CV JSON
    must not crash plan_pages with an uncaught KeyError - --allow-empty-section
    exists precisely to let this case through as an empty block."""

    def test_markers_missing_path_renders_empty_not_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            import render

            settings = render.RenderSettings(ref_year=2026, window=6, recent_label="x", excluded_funding_statuses=())
            mapping = {"entries": [{"cv_path": "absent", "page_id": 301, "mode": "markers", "marker": "m"}]}
            pages = push_wp.plan_pages(mapping, {}, data_dir, settings)
            self.assertEqual(pages[0]["blocks"][0]["html"], "")

    def test_replace_missing_path_renders_empty_not_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            import render

            settings = render.RenderSettings(ref_year=2026, window=6, recent_label="x", excluded_funding_statuses=())
            mapping = {"entries": [{"cv_path": "absent", "page_id": 302, "mode": "replace"}]}
            pages = push_wp.plan_pages(mapping, {}, data_dir, settings)
            self.assertEqual(pages[0]["blocks"][0]["html"], "")


class TestNormalizeBlock(unittest.TestCase):
    def test_crlf_and_strip(self):
        self.assertEqual(push_wp.normalize_block("  a\r\nb  \r\n"), "a\nb")


class TestRunPush(unittest.TestCase):
    def _fixture(self, tmp, entries, data, **client_kwargs):
        data_dir = make_data_dir(tmp, {})
        import render

        settings = render.RenderSettings(ref_year=2026, window=6, recent_label="Six dernières années", excluded_funding_statuses=())
        mapping = {"entries": entries}
        pages = push_wp.plan_pages(mapping, data, data_dir, settings)
        client = _fixtures.FakeClient(**client_kwargs)
        return pages, client

    def test_edit_context_and_raw_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages, client = self._fixture(
                tmp, [_one_financement_entry(201)], {"financement": [grant()]}, pages={}, raw_missing=True
            )
            results = push_wp.run_push(client, pages, apply=False)
            self.assertEqual(results[0]["status"], "failed")
            self.assertIn("content.raw", results[0]["error"])
            self.assertTrue(all(params.get("context") == "edit" for _route, params in client.gets))

    def test_dry_run_never_puts(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages, client = self._fixture(
                tmp,
                [_one_financement_entry(201)],
                {"financement": [grant()]},
                pages={201: "<!-- cvsync:fin-r -->old<!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"},
            )
            results = push_wp.run_push(client, pages, apply=False)
            self.assertEqual(results[0]["status"], "would-change")
            self.assertEqual(client.puts, [])

    def test_unchanged_not_put(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = {"financement": [grant()]}
            pages, client = self._fixture(tmp, [_one_financement_entry(201)], data, pages={})
            # Prime the fake page with content already matching the rendered blocks.
            built = ""
            for block in pages[0]["blocks"]:
                marker = block["marker"]
                built += "<!-- cvsync:%s -->\n%s\n<!-- /cvsync:%s -->" % (marker, block["html"], marker)
            client.pages[201] = built
            results = push_wp.run_push(client, pages, apply=True)
            self.assertEqual(results[0]["status"], "unchanged")
            self.assertEqual(client.puts, [])

    def test_empty_history_clears_stale_marker_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            # grant() is recent under the default settings, so history is empty;
            # the page still carries content from an earlier run when it wasn't.
            data = {"financement": [grant()]}
            pages, client = self._fixture(
                tmp,
                [_one_financement_entry(201)],
                data,
                pages={
                    201: "<!-- cvsync:fin-r -->old<!-- /cvsync:fin-r -->"
                    "<!-- cvsync:fin-h -->Projet fictif stale, 2015<!-- /cvsync:fin-h -->"
                },
            )
            markers = {block["marker"] for block in pages[0]["blocks"]}
            self.assertIn("fin-h", markers, "the history marker must always be planned, even when empty")
            results = push_wp.run_push(client, pages, apply=True)
            self.assertEqual(results[0]["status"], "updated")
            self.assertNotIn("Projet fictif stale", client.pages[201])

    def test_one_put_per_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            entries = [_one_financement_entry(201), dict(_one_financement_entry(201), cv_path="implications", renderer="implications", recent_marker="imp-r", history_marker="imp-h")]
            data = {"financement": [grant()], "implications": []}
            pages, client = self._fixture(
                tmp,
                entries,
                data,
                pages={
                    201: "<!-- cvsync:fin-r --><!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"
                    "<!-- cvsync:imp-r --><!-- /cvsync:imp-r --><!-- cvsync:imp-h --><!-- /cvsync:imp-h -->"
                },
            )
            self.assertEqual(len(pages), 1)
            results = push_wp.run_push(client, pages, apply=True)
            self.assertEqual(len(client.puts), 1)
            self.assertEqual(len(client.gets), 2)

    def test_dropped_write_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages, client = self._fixture(
                tmp, [_one_financement_entry(201)], {"financement": [grant()]},
                pages={201: "<!-- cvsync:fin-r -->old<!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"},
                drop_writes=True,
            )
            results = push_wp.run_push(client, pages, apply=True)
            self.assertEqual(results[0]["status"], "failed")

    def test_put_timeout_confirmed_by_readback(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages, client = self._fixture(
                tmp, [_one_financement_entry(201)], {"financement": [grant()]},
                pages={201: "<!-- cvsync:fin-r -->old<!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"},
                put_raises=wp_errors.WpWriteUnconfirmed("timeout"),
            )
            results = push_wp.run_push(client, pages, apply=True)
            self.assertEqual(results[0]["status"], "updated")
            self.assertTrue(any("timeout" in n for n in results[0]["notes"]))

    def test_put_timeout_lost_write_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages, client = self._fixture(
                tmp, [_one_financement_entry(201)], {"financement": [grant()]},
                pages={201: "<!-- cvsync:fin-r -->old<!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"},
                put_raises=wp_errors.WpWriteUnconfirmed("timeout"),
                drop_writes=True,
            )
            results = push_wp.run_push(client, pages, apply=True)
            self.assertEqual(results[0]["status"], "failed")

    def test_put_http_error_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages, client = self._fixture(
                tmp, [_one_financement_entry(201)], {"financement": [grant()]},
                pages={201: "<!-- cvsync:fin-r -->old<!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"},
                put_status=403,
            )
            results = push_wp.run_push(client, pages, apply=True)
            self.assertEqual(results[0]["status"], "failed")
            self.assertIn("403", results[0]["error"])

    def test_backup_written_before_put_when_data_dir_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            import render

            settings = render.RenderSettings(ref_year=2026, window=6, recent_label="x", excluded_funding_statuses=())
            pages = push_wp.plan_pages({"entries": [_one_financement_entry(201)]}, {"financement": [grant()]}, data_dir, settings)
            client = _fixtures.FakeClient(
                pages={201: "<!-- cvsync:fin-r -->old pre-image<!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"}
            )
            fixed_now = unittest.mock.Mock(return_value=unittest.mock.Mock(strftime=lambda fmt: "20261006T120000Z"))
            results = push_wp.run_push(client, pages, apply=True, data_dir=data_dir, now=fixed_now)
            self.assertEqual(results[0]["status"], "updated")
            backup_file = data_dir / "backups" / "page-201-20261006T120000Z.html"
            self.assertTrue(backup_file.is_file())
            self.assertIn("old pre-image", backup_file.read_text(encoding="utf-8"))

    def test_no_backup_without_data_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages, client = self._fixture(
                tmp, [_one_financement_entry(201)], {"financement": [grant()]},
                pages={201: "<!-- cvsync:fin-r -->old<!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"},
            )
            results = push_wp.run_push(client, pages, apply=True)
            self.assertEqual(results[0]["status"], "updated")

    def test_no_backup_on_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            import render

            settings = render.RenderSettings(ref_year=2026, window=6, recent_label="x", excluded_funding_statuses=())
            pages = push_wp.plan_pages({"entries": [_one_financement_entry(201)]}, {"financement": [grant()]}, data_dir, settings)
            client = _fixtures.FakeClient(
                pages={201: "<!-- cvsync:fin-r -->old<!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"}
            )
            results = push_wp.run_push(client, pages, apply=False, data_dir=data_dir)
            self.assertEqual(results[0]["status"], "would-change")
            self.assertFalse((data_dir / "backups").exists())

    def test_concurrent_edit_detected_refuses_without_writing(self):
        # Q6 (PR #50 review, owner decision 2026-10-16): the page's
        # modified_gmt changed between the initial GET and the pre-PUT
        # re-check - someone edited it while this push ran. Must refuse
        # rather than overwrite, and no PUT may be sent.
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            import render

            settings = render.RenderSettings(ref_year=2026, window=6, recent_label="x", excluded_funding_statuses=())
            pages = push_wp.plan_pages(
                {"entries": [_one_financement_entry(201)]}, {"financement": [grant()]}, data_dir, settings
            )
            client = _fixtures.FakeClient(
                pages={201: "<!-- cvsync:fin-r -->old<!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"},
                modified_gmt_values=["2026-01-01T00:00:00", "2026-01-02T00:00:00"],
            )
            results = push_wp.run_push(client, pages, apply=True, data_dir=data_dir)
        self.assertEqual(results[0]["status"], "failed")
        self.assertIn("changed since it was read", results[0]["error"])
        self.assertEqual(client.puts, [])
        self.assertFalse((data_dir / "backups").exists())

    def test_unchanged_modified_gmt_still_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            import render

            settings = render.RenderSettings(ref_year=2026, window=6, recent_label="x", excluded_funding_statuses=())
            pages = push_wp.plan_pages(
                {"entries": [_one_financement_entry(201)]}, {"financement": [grant()]}, data_dir, settings
            )
            client = _fixtures.FakeClient(
                pages={201: "<!-- cvsync:fin-r -->old<!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"},
                modified_gmt_values=["2026-01-01T00:00:00", "2026-01-01T00:00:00"],
            )
            results = push_wp.run_push(client, pages, apply=True, data_dir=data_dir)
        self.assertEqual(results[0]["status"], "updated")
        self.assertEqual(len(client.puts), 1)

    def test_missing_modified_gmt_skips_check_with_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            import render

            settings = render.RenderSettings(ref_year=2026, window=6, recent_label="x", excluded_funding_statuses=())
            pages = push_wp.plan_pages(
                {"entries": [_one_financement_entry(201)]}, {"financement": [grant()]}, data_dir, settings
            )
            client = _fixtures.FakeClient(
                pages={201: "<!-- cvsync:fin-r -->old<!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"}
            )
            results = push_wp.run_push(client, pages, apply=True, data_dir=data_dir)
        self.assertEqual(results[0]["status"], "updated")
        self.assertTrue(any("concurrent-edit check skipped" in n for n in results[0]["notes"]))


class TestMainCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data_dir = Path(self.tmp.name) / "data"
        self.data_dir.mkdir()

    def _mapping_and_cv(self, entries=None, data=None):
        entries = entries if entries is not None else [_one_financement_entry(201)]
        data = data if data is not None else {"financement": [grant()]}
        _write_mapping(self.data_dir, entries)
        _write_cv(self.data_dir, data)
        return data

    def test_apply_requires_yes(self):
        self._mapping_and_cv()
        client = _fixtures.FakeClient(pages={201: "<!-- cvsync:fin-r --><!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"})
        code = push_wp.main(
            ["--data-dir", str(self.data_dir), "--apply"],
            environ={},
            client_factory=lambda *a: client,
        )
        self.assertEqual(code, 2)
        self.assertEqual(client.gets, [])
        self.assertEqual(client.puts, [])

    def test_json_report_on_refusal(self):
        self._mapping_and_cv()
        client = _fixtures.FakeClient(pages={201: "<!-- cvsync:fin-r --><!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = push_wp.main(
                ["--data-dir", str(self.data_dir), "--apply", "--json"],
                environ={},
                client_factory=lambda *a: client,
            )
        self.assertEqual(code, 2)
        report = json.loads(buf.getvalue())
        self.assertEqual(report["exit_code"], 2)
        self.assertIn("--yes", report["error"])

    def test_missing_credentials_refused_not_raised(self):
        self._mapping_and_cv()
        # No client_factory: exercises the real make_session/client_from_config path.
        code = push_wp.main(["--data-dir", str(self.data_dir), "--allow-empty-section"], environ={})
        self.assertEqual(code, 2)

    def test_empty_section_refused(self):
        self._mapping_and_cv(data={"financement": []})
        client = _fixtures.FakeClient(pages={})
        code = push_wp.main(["--data-dir", str(self.data_dir)], environ={}, client_factory=lambda *a: client)
        self.assertEqual(code, 2)

    def test_empty_section_allowed_with_flag(self):
        self._mapping_and_cv(data={"financement": []})
        client = _fixtures.FakeClient(pages={201: "<!-- cvsync:fin-r --><!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"})
        code = push_wp.main(
            ["--data-dir", str(self.data_dir), "--allow-empty-section"],
            environ={},
            client_factory=lambda *a: client,
        )
        self.assertEqual(code, 0)

    def test_gate_blocks_before_network(self):
        self._mapping_and_cv()
        client = _fixtures.FakeClient(pages={})
        with unittest.mock.patch(
            "push_wp.verify_mapping",
            return_value={"unapproved": [["financement", "Titre Inventé"]], "not_covered": []},
        ):
            code = push_wp.main(["--data-dir", str(self.data_dir)], environ={}, client_factory=lambda *a: client)
        self.assertEqual(code, 2)
        self.assertEqual(client.gets, [])
        self.assertEqual(client.puts, [])

    def test_json_report_shape(self):
        self._mapping_and_cv()
        client = _fixtures.FakeClient(pages={201: "<!-- cvsync:fin-r --><!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = push_wp.main(["--data-dir", str(self.data_dir), "--json"], environ={}, client_factory=lambda *a: client)
        self.assertEqual(code, 0)
        report = json.loads(buf.getvalue())
        for key in ("site", "apply", "gate", "pages", "exit_code"):
            self.assertIn(key, report)

    def test_secret_never_printed(self):
        self._mapping_and_cv()
        client = _fixtures.FakeClient(pages={201: "<!-- cvsync:fin-r --><!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"})
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            push_wp.main(
                ["--data-dir", str(self.data_dir), "--json"],
                environ={"WP_APP_USER": "alice", "WP_APP_PASSWORD": "S3CRET-PW"},
                client_factory=lambda *a: client,
            )
        self.assertNotIn("S3CRET-PW", out.getvalue())
        self.assertNotIn("S3CRET-PW", err.getvalue())

    def test_missing_snippet_chars_key_refused_not_raised(self):
        # code-review finding #2 (PR #50 round 3): http.error_body_snippet_chars
        # is read deep inside _process_page, which run_push() calls OUTSIDE
        # main()'s own try/except WpRefusal block (that block already closed).
        # A stale operator config missing the key used to escape uncaught
        # instead of being refused cleanly like every other missing key.
        self._mapping_and_cv()
        client = _fixtures.FakeClient(
            pages={201: "<!-- cvsync:fin-r --><!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"},
            put_status=500,
        )
        stripped = wp_config.load_config()
        del stripped["http"]["error_body_snippet_chars"]
        with unittest.mock.patch("push_wp.load_config", return_value=stripped):
            code = push_wp.main(
                ["--data-dir", str(self.data_dir), "--apply", "--yes"],
                environ={},
                client_factory=lambda *a: client,
            )
        self.assertEqual(code, 2)

    def test_requests_not_imported(self):
        code = (
            "import sys; sys.path.insert(0, r'%s'); import push_wp, verify_titles, render; "
            "print('requests' in sys.modules)" % str(SCRIPTS)
        )
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.stdout.strip(), "False", result.stderr)


# ==================================================================== plan 3
# Consent signal (task 1, D-U5/owner decision 1), the anti-leak scan wired
# into preview, dry-run and apply alike (task 2, D-U2 depth 2), drift
# detection and the push baseline dataset/state.json (task 3, D-U6).
# Fictitious data only (R34).

CANARY = "SecretFunderXYZ-918273645"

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
PHQ_MAPPING_YAML = (
    "site: https://portfolio.example.org/researcher\n"
    "ref_year: 2026\nrecent_window: 6\n"
    'recent_label: "{window} dernieres annees"\n'
    "excluded_funding_statuses: []\n"
    "entries:\n"
    "  - cv_path: etudiants\n    page_id: 105\n    mode: split\n"
    "    renderer: phq\n    source: dataset\n    owner_name: 'Otis, M.'\n"
    "    recent_marker: phq-r\n    history_marker: phq-h\n"
)
SCAFFOLD_102 = ("<!-- cvsync:imp-r --><!-- /cvsync:imp-r -->"
                "<!-- cvsync:imp-h --><!-- /cvsync:imp-h -->")
SCAFFOLD_105 = ("<!-- cvsync:phq-r --><!-- /cvsync:phq-r -->"
                "<!-- cvsync:phq-h --><!-- /cvsync:phq-h -->")
SCAFFOLD_103 = ("<!-- cvsync:svc-r --><!-- /cvsync:svc-r -->"
                "<!-- cvsync:svc-h --><!-- /cvsync:svc-h -->")


def _phq_record(rid, publish, consent=None):
    rec = {"id": rid, "etudiant": "Etudiant Fictif Consent", "type_diplome": "Doctorat",
           "statut": "En cours", "debut": "2024-09", "fin": "",
           "role": "Directeur de recherche", "titre_projet": "Projet fictif"}
    if publish is not None:
        rec["publish"] = publish
    if consent is not None:
        rec["consent"] = consent
    return rec


def _impl_record(rid, nom="Comite Fictif Visible", **over):
    rec = {"id": rid, "categorie": "comite", "nom": nom, "role": "Membre",
           "organisation": "O", "debut": "2024-01", "fin": "2025-06"}
    rec.update(over)
    return rec


def _update_env(root, mapping_text=UPDATE_MAPPING_YAML, types=None):
    """Data dir for an update-mode CLI test: dataset + mapping + cv JSON."""
    data = make_data_dir(root, {})
    (data / "config").mkdir(exist_ok=True)
    (data / "config" / "mapping.yaml").write_text(mapping_text, encoding="utf-8")
    (data / "cihr.json").write_text(json.dumps({}), encoding="utf-8")
    if types is not None:
        write_dataset(data, types)
    return Path(data)


class TestConsentSignal(unittest.TestCase):
    # Task 1 (D-U5, owner decision 1): a NON-BLOCKING signal. A published
    # phq record whose recorded consent block is incomplete lists its id;
    # it never refuses, never withdraws, never asserts absence (the tool
    # cannot know), and no line carries a record field value.

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_published_phq_without_consent_is_signalled(self):
        self.assertEqual(
            dataset.consent_signal({"phq": [_phq_record("stu-no-consent", True)]}),
            ["stu-no-consent"])

    def test_complete_consent_block_clears(self):
        rec = _phq_record("stu-ok", True,
                          consent={"given": True, "date": "2024-05-01", "source": "formulaire signe"})
        self.assertEqual(dataset.consent_signal({"phq": [rec]}), [])

    def test_incomplete_blocks_still_signal(self):
        # every incomplete spelling signals the id - the block is judged
        # AS RECORDED and stored verbatim, never rewritten (decision 1).
        for consent in (
            {"given": False, "date": "2024-05-01", "source": "x"},
            {"given": True, "source": "x"},
            {"given": True, "date": "2024-05-01", "source": "   "},
            {"given": True, "date": "not a date", "source": "x"},
            {},
            "pas un mapping",
        ):
            ids = dataset.consent_signal({"phq": [_phq_record("stu-i", True, consent)]})
            self.assertEqual(ids, ["stu-i"], str(consent))

    def test_withheld_phq_not_signalled(self):
        # publish:false: nothing reaches the page; publish itself is the
        # owner's gate (decision 1) and there is nothing to watch.
        self.assertEqual(dataset.consent_signal({"phq": [_phq_record("stu-off", False)]}), [])

    def test_non_phq_types_never_appear(self):
        ds = {"implications": [_impl_record("imp-1")], "phq": [_phq_record("stu-2", True)]}
        self.assertEqual(dataset.consent_signal(ds), ["stu-2"])

    def _run_push(self, data, client=None, argv_extra=()):
        client = client or _fixtures.FakeClient(pages={105: SCAFFOLD_105})
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = push_wp.main(["--data-dir", str(data), "--json"] + list(argv_extra),
                                environ={}, client_factory=lambda *a: client)
        return code, out.getvalue(), err.getvalue(), client

    def test_push_signals_and_still_runs(self):
        data = _update_env(self._tmp.name, PHQ_MAPPING_YAML,
                           {"phq": [_phq_record("stu-signal", True)]})
        code, out, err, client = self._run_push(data)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out)["consent_signal"], ["stu-signal"])
        lines = [l for l in err.splitlines() if "stu-signal" in l]
        self.assertTrue(lines, err)
        self.assertNotIn("Etudiant Fictif Consent", lines[0])   # ids only, F9c

    def test_push_apply_still_pushes(self):
        # decision 1 at its hardest: consent incomplete, --apply goes
        # through - the signal never blocks a push.
        data = _update_env(self._tmp.name, PHQ_MAPPING_YAML,
                           {"phq": [_phq_record("stu-signal", True)]})
        code, out, err, client = self._run_push(data, argv_extra=("--apply", "--yes"))
        self.assertEqual(code, 0, out + err)
        self.assertTrue(client.puts)
        self.assertEqual(json.loads(out)["consent_signal"], ["stu-signal"])

    def test_no_line_asserts_absence(self):
        # the signal speaks of what is RECORDED, never of consent being
        # absent (the tool cannot know) - the phrasing is pinned.
        data = _update_env(self._tmp.name, PHQ_MAPPING_YAML,
                           {"phq": [_phq_record("stu-signal", True)]})
        code, out, err, _ = self._run_push(data)
        line = [l for l in err.splitlines() if "stu-signal" in l][0].lower()
        for banned in ("lack", "manque", "sans consentement", "without consent", "no consent"):
            self.assertNotIn(banned, line)

    def test_provided_consent_clears_signal(self):
        rec = _phq_record("stu-ok", True,
                          consent={"given": True, "date": "2024-05-01", "source": "formulaire"})
        data = _update_env(self._tmp.name, PHQ_MAPPING_YAML, {"phq": [rec]})
        code, out, err, _ = self._run_push(data)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out)["consent_signal"], [])

    def test_preview_signals_by_id(self):
        data = _update_env(self._tmp.name, PHQ_MAPPING_YAML,
                           {"phq": [_phq_record("stu-prev", True)]})
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = preview.main(["--data-dir", str(data), "--json"], environ={})
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        self.assertEqual(json.loads(out.getvalue())["consent_signal"], ["stu-prev"])


class TestScanWiring(unittest.TestCase):
    # Task 2 (spec D-U2 depth 2, D6's before-any-network position): the scan
    # runs in preview, dry-run and apply alike. A withheld value planted in
    # another record's public field is caught BEFORE any HTTP call, named by
    # id:field, echoing nothing. Fixtures: the withheld record is a
    # publish:false phq record whose every >=minimum-length field is
    # distinctive - a withheld record carrying a common word ("comite",
    # "membre") DOES accuse the innocent page fail-closed (plan 1's
    # documented F3 class), so fixtures must not rely on one.

    HIDDEN_VALUE = "These cachee fictive omega"
    HIDDEN_PHQ = {"id": "stu-hidden", "etudiant": "Doe, Jayne",
                  "type_diplome": "Msc",              # 3 chars: EXEMPT (< min), withheld structurally
                  "statut": "Termine", "debut": "2020-09", "fin": "",
                  "role": "Directeur de recherche",
                  "titre_projet": HIDDEN_VALUE, "publish": False}
    LEAK_TYPES = {"implications": [
        _impl_record("imp-visible", "Comite Fictif Visible", description=HIDDEN_VALUE)],
        "phq": [HIDDEN_PHQ]}
    CLEAN_TYPES = {"implications": [
        _impl_record("imp-visible", "Comite Fictif Visible",
                     description="Propos distincts alpha bravo")],
        "phq": [HIDDEN_PHQ]}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def _run_push(self, types, argv_extra=()):
        data = _update_env(self._tmp.name, UPDATE_MAPPING_YAML, types)
        client = _fixtures.FakeClient(pages={102: SCAFFOLD_102})
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = push_wp.main(["--data-dir", str(data), "--json"] + list(argv_extra),
                                environ={}, client_factory=lambda *a: client)
        return code, out.getvalue(), err.getvalue(), client

    def test_dry_run_refuses_before_any_network_call(self):
        code, out, err, client = self._run_push(self.LEAK_TYPES)
        self.assertEqual(code, 2, out + err)
        self.assertEqual(client.gets, [])
        self.assertEqual(client.puts, [])
        self.assertIn("stu-hidden", out + err)          # names the record id...
        self.assertIn("titre_projet", out + err)        # ...and the field...
        self.assertNotIn(self.HIDDEN_VALUE, out + err)  # ...never the value

    def test_apply_refuses_before_any_network_call(self):
        code, out, err, client = self._run_push(self.LEAK_TYPES, ("--apply", "--yes"))
        self.assertEqual(code, 2)
        self.assertEqual(client.gets, [])
        self.assertEqual(client.puts, [])

    def test_preview_refuses_cleanly(self):
        data = _update_env(self._tmp.name, UPDATE_MAPPING_YAML, self.LEAK_TYPES)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = preview.main(["--data-dir", str(data), "--json"], environ={})
        self.assertEqual(code, 2, out.getvalue() + err.getvalue())
        self.assertIn("stu-hidden", out.getvalue() + err.getvalue())
        self.assertNotIn(self.HIDDEN_VALUE, out.getvalue() + err.getvalue())

    def test_clean_dataset_passes_dry_run_and_apply(self):
        code, out, err, _ = self._run_push(self.CLEAN_TYPES)
        self.assertEqual(code, 0, out + err)
        code, out, err, _ = self._run_push(self.CLEAN_TYPES, ("--apply", "--yes"))
        self.assertEqual(code, 0, out + err)

    def test_exempt_short_values_reported_not_silent(self):
        # R8: below the configured minimum a withheld value is exempt from
        # the search but stays structurally withheld; the report says so by
        # id:field, never the value.
        code, out, err, _ = self._run_push(self.CLEAN_TYPES)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out)["scan"]["exempt"], ["stu-hidden:type_diplome"])

    def test_scan_covers_every_entry_not_just_the_last(self):
        # R35 (plan 3): preview built its scan texts PER ENTRY, so only the
        # LAST dataset entry's blocks ever reached the scan: a leak planted
        # in the FIRST entry's public field passed preview (exit 0) while
        # push refused (exit 2) - the same preview/push divergence plan 2's
        # S2-A charged. Both entrypoints must see every rendered block,
        # whatever entry produced it, whatever the entry's source. The
        # clean guard (identical dataset without the plant) proves the
        # position, not an unrelated refusal, is what divides them.
        TWO_SOURCE = UPDATE_MAPPING_YAML + (
            "  - cv_path: services\n    page_id: 103\n    mode: split\n"
            "    renderer: services\n    source: dataset\n"
            "    recent_marker: svc-r\n    history_marker: svc-h\n")
        SCAFFOLD = {102: SCAFFOLD_102, 103: SCAFFOLD_103}
        svc_clean = {"id": "svc-1", "type": "media", "sujet": "Entrevue Beta Unique",
                     "diffuseur": "Emetteur Omega", "chaine": "Canal Unique",
                     "date": "2024-03"}

        def types_planted(where):
            impl = _impl_record("imp-visible", "Comite Alpha Visible")
            svc = dict(svc_clean)
            if where == "first":
                impl["description"] = self.HIDDEN_VALUE
            elif where == "last":
                svc["chaine"] = self.HIDDEN_VALUE
            else:
                impl["description"] = "Propos distincts alpha bravo"
            return {"implications": [impl], "services": [svc], "phq": [self.HIDDEN_PHQ]}

        for where in ("first", "last"):
            data = _update_env(self._tmp.name, TWO_SOURCE, types_planted(where))
            client = _fixtures.FakeClient(pages=dict(SCAFFOLD))
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code_push = push_wp.main(["--data-dir", str(data), "--json"],
                                         environ={}, client_factory=lambda *a: client)
            self.assertEqual(code_push, 2, "%s plant: push passed" % where)
            self.assertEqual(client.gets, [], where)
            self.assertIn("stu-hidden", out.getvalue(), where)
            out2, err2 = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
                code_prev = preview.main(["--data-dir", str(data), "--json"], environ={})
            self.assertEqual(
                code_prev, 2,
                "%s plant: preview passed a leak push refused (S2-A lesson)" % where)
            blob = out.getvalue() + err.getvalue() + out2.getvalue() + err2.getvalue()
            self.assertNotIn(self.HIDDEN_VALUE, blob)

        # fixture guard: without the plant BOTH entrypoints pass - the
        # refusals above are the scan, not a mapping/gate artifact.
        data = _update_env(self._tmp.name, TWO_SOURCE, types_planted("none"))
        client = _fixtures.FakeClient(pages=dict(SCAFFOLD))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code_push = push_wp.main(["--data-dir", str(data), "--json"],
                                     environ={}, client_factory=lambda *a: client)
        self.assertEqual(code_push, 0, out.getvalue() + err.getvalue())
        out2, err2 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
            code_prev = preview.main(["--data-dir", str(data), "--json"], environ={})
        self.assertEqual(code_prev, 0, out2.getvalue() + err2.getvalue())

    def test_preview_and_push_report_the_same_location(self):
        # one seam means one report: the same withheld value in the same
        # block yields byte-identical FUITE lines and the same detail in
        # the REFUS line of both CLIs (F9c: id:field and location, never
        # the value). A per-entry location spelling in either CLI breaks
        # this equality (the fix that motivated it: preview scanned only
        # the last entry's blocks).
        data = _update_env(self._tmp.name, UPDATE_MAPPING_YAML, self.LEAK_TYPES)
        client = _fixtures.FakeClient(pages={102: SCAFFOLD_102})
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code_push = push_wp.main(["--data-dir", str(data), "--json"], environ={},
                                     client_factory=lambda *a: client)
        self.assertEqual(code_push, 2, out.getvalue() + err.getvalue())
        out2, err2 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
            code_prev = preview.main(["--data-dir", str(data), "--json"], environ={})
        self.assertEqual(code_prev, 2)
        push_lines = [l for l in err.getvalue().splitlines() if l.startswith("FUITE :")]
        prev_lines = [l for l in err2.getvalue().splitlines() if l.startswith("FUITE :")]
        self.assertTrue(push_lines, err.getvalue())
        self.assertEqual(push_lines, prev_lines)
        push_refus = [l for l in err.getvalue().splitlines() if l.startswith("REFUS:")]
        prev_refus = [l for l in err2.getvalue().splitlines() if l.startswith("REFUS:")]
        self.assertEqual(
            [l.replace("refused the push", "refused the preview") for l in push_refus],
            prev_refus, (push_refus, prev_refus))
        self.assertTrue(any("stu-hidden:titre_projet in 102 [implications:recent]" in l
                            for l in push_lines), str(push_lines))
        self.assertNotIn(self.HIDDEN_VALUE, out.getvalue() + err.getvalue()
                         + out2.getvalue() + err2.getvalue())

    def test_migration_mode_untouched(self):
        # acceptance: a cv-only push runs no dataset scan and gains no keys.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = make_data_dir(tmp.name, {})
        _write_mapping(data, [_one_financement_entry(201)])
        _write_cv(data, {"financement": [grant()]})
        client = _fixtures.FakeClient(
            pages={201: "<!-- cvsync:fin-r --><!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = push_wp.main(["--data-dir", str(data), "--json"], environ={},
                                client_factory=lambda *a: client)
        self.assertEqual(code, 0)
        report = json.loads(out.getvalue())
        for key in ("scan", "consent_signal", "drift"):
            self.assertNotIn(key, report)


class TestDriftAndState(unittest.TestCase):
    # Task 3 (spec D-U6, owner decision 3): dataset/state.json holds one
    # {hash, pushed_on} per marker as last verified. A hand edit inside a
    # marker since the last push is a stop-and-ask anomaly: exit 2, the
    # diff shown on stderr, no PUT. --accept-drift --yes proceeds over the
    # existing pre-write backup and re-baselines. A failed read-back leaves
    # state untouched. The first update-mode push reports no_baseline.

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.t = ["--today", "2026-06-01"]

    def _state_path(self, data):
        return Path(data) / "dataset" / "state.json"

    def _run(self, data, client, argv_extra=()):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = push_wp.main(["--data-dir", str(data), "--json"] + self.t
                                + list(argv_extra),
                                environ={}, client_factory=lambda *a: client)
        return code, out.getvalue(), err.getvalue()

    def _baseline(self, data):
        client = _fixtures.FakeClient(pages={102: SCAFFOLD_102})
        code, out, err = self._run(data, client, ("--apply", "--yes"))
        self.assertEqual(code, 0, out + err)
        return client

    def test_first_push_no_baseline_establishes_state(self):
        data = _update_env(self._tmp.name, UPDATE_MAPPING_YAML,
                           {"implications": [_impl_record("imp-1")]})
        client = _fixtures.FakeClient(pages={102: SCAFFOLD_102})
        code, out, err = self._run(data, client, ("--apply", "--yes"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out)["drift"]["status"], "no_baseline")
        state = json.loads(self._state_path(data).read_text(encoding="utf-8"))
        self.assertEqual(sorted(state), ["imp-h", "imp-r"])
        for entry in state.values():
            self.assertEqual(entry["pushed_on"], "2026-06-01")   # the injected --today (R19)
            self.assertEqual(len(entry["hash"]), 64)             # sha256 hex, never raw html

    def test_hand_edited_block_refuses_with_diff_zero_put(self):
        data = _update_env(self._tmp.name, UPDATE_MAPPING_YAML,
                           {"implications": [_impl_record("imp-1")]})
        client1 = self._baseline(data)
        edited = client1.pages[102].replace(
            # plan 4 (D-U8.2) stated deviation: the formatted block ends
            # with a final newline, so the marker seam carries one more
            # blank line than the condensed one did - the needle follows
            # the render, the test's meaning (a real hand edit) unchanged.
            "</ul>\n\n<!-- /cvsync:imp-r -->",
            "<p>main ajoutee par un humain</p></ul>\n\n<!-- /cvsync:imp-r -->")
        self.assertNotEqual(edited, client1.pages[102])          # fixture guard: the edit landed
        state_before = self._state_path(data).read_bytes()
        client2 = _fixtures.FakeClient(pages={102: edited})
        code, out, err = self._run(data, client2, ("--apply", "--yes"))
        self.assertEqual(code, 2, out + err)
        self.assertEqual(client2.puts, [])
        report = json.loads(out)
        self.assertEqual(report["drift"]["status"], "drift")
        self.assertEqual(report["pages"][0]["status"], "drift")
        self.assertEqual([d["marker"] for d in report["pages"][0]["drifts"]], ["imp-r"])
        self.assertIn("main ajoutee par un humain", err)          # the diff shows the hand edit
        self.assertIn("--accept-drift", err)                      # and names the way through
        self.assertNotIn("main ajoutee par un humain", out)       # never in the JSON report
        self.assertEqual(self._state_path(data).read_bytes(), state_before)

    def test_accept_drift_pushes_and_backup_holds_the_hand_edit(self):
        data = _update_env(self._tmp.name, UPDATE_MAPPING_YAML,
                           {"implications": [_impl_record("imp-1")]})
        client1 = self._baseline(data)
        edited = client1.pages[102].replace(
            # plan 4 (D-U8.2) stated deviation: the formatted block ends
            # with a final newline, so the marker seam carries one more
            # blank line than the condensed one did - the needle follows
            # the render, the test's meaning (a real hand edit) unchanged.
            "</ul>\n\n<!-- /cvsync:imp-r -->",
            "<p>main ajoutee par un humain</p></ul>\n\n<!-- /cvsync:imp-r -->")
        client2 = _fixtures.FakeClient(pages={102: edited})
        code, out, err = self._run(data, client2, ("--apply", "--yes", "--accept-drift"))
        self.assertEqual(code, 0, out + err)
        self.assertTrue(client2.puts)
        backups = list((Path(data) / "backups").glob("page-102-*.html"))
        self.assertTrue(backups, "the pre-write backup must exist")
        self.assertIn("main ajoutee par un humain",
                      max(backups, key=lambda p: p.name).read_text(encoding="utf-8"))
        # the accepted overwrite re-baselines: the next run sees no drift
        client3 = _fixtures.FakeClient(pages={102: client2.pages[102]})
        code, out, err = self._run(data, client3, ("--apply", "--yes"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(client3.puts, [])                        # already current: no write
        self.assertEqual(json.loads(out)["drift"]["status"], "baselined")

    def test_dry_run_never_writes_state(self):
        data = _update_env(self._tmp.name, UPDATE_MAPPING_YAML,
                           {"implications": [_impl_record("imp-1")]})
        client = _fixtures.FakeClient(pages={102: SCAFFOLD_102})
        code, out, err = self._run(data, client)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(self._state_path(data).exists())

    def test_failed_readback_leaves_state_untouched(self):
        data = _update_env(self._tmp.name, UPDATE_MAPPING_YAML,
                           {"implications": [_impl_record("imp-1")]})
        client1 = self._baseline(data)
        before = self._state_path(data).read_bytes()
        # a second record makes the planned blocks differ from the live
        # page (so the run reaches the PUT) while the live page STILL
        # equals the baseline (no drift trip): the drop_writes client then
        # loses the write and the read-back refuses - state must not move.
        path = Path(data) / "dataset" / "implications.yaml"
        recs = yaml.safe_load(path.read_text(encoding="utf-8"))
        recs.append(_impl_record("imp-2", nom="Comite Fictif Deux"))
        path.write_text(yaml.safe_dump(recs, allow_unicode=True), encoding="utf-8")
        client2 = _fixtures.FakeClient(pages={102: client1.pages[102]}, drop_writes=True)
        code, out, err = self._run(data, client2, ("--apply", "--yes"))
        self.assertEqual(code, 1, out + err)                     # a failure, not a refusal
        self.assertEqual(self._state_path(data).read_bytes(), before)

    def test_no_state_written_on_first_failed_push(self):
        data = _update_env(self._tmp.name, UPDATE_MAPPING_YAML,
                           {"implications": [_impl_record("imp-1")]})
        client = _fixtures.FakeClient(pages={102: SCAFFOLD_102}, drop_writes=True)
        code, out, err = self._run(data, client, ("--apply", "--yes"))
        self.assertEqual(code, 1)
        self.assertFalse(self._state_path(data).exists())

    def test_accept_drift_without_yes_refused(self):
        data = _update_env(self._tmp.name, UPDATE_MAPPING_YAML,
                           {"implications": [_impl_record("imp-1")]})
        client = _fixtures.FakeClient(pages={102: SCAFFOLD_102})
        code, out, err = self._run(data, client, ("--accept-drift",))
        self.assertEqual(code, 2)
        self.assertIn("--yes", out + err)
        self.assertEqual(client.gets, [])

    def test_unchanged_page_rebaselines_without_state_write(self):
        # a page already at the baseline status needs no re-baseline: the
        # state file must not gain a new pushed_on with nothing pushed.
        data = _update_env(self._tmp.name, UPDATE_MAPPING_YAML,
                           {"implications": [_impl_record("imp-1")]})
        client1 = self._baseline(data)
        client2 = _fixtures.FakeClient(pages={102: client1.pages[102]})
        code, out, err = self._run(data, client2, ("--apply", "--yes"))
        self.assertEqual(code, 0, out + err)
        state = json.loads(self._state_path(data).read_text(encoding="utf-8"))
        self.assertEqual(state["imp-r"]["pushed_on"], "2026-06-01")

    def test_migration_mode_writes_no_state(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = make_data_dir(tmp.name, {})
        _write_mapping(data, [_one_financement_entry(201)])
        _write_cv(data, {"financement": [grant()]})
        client = _fixtures.FakeClient(
            pages={201: "<!-- cvsync:fin-r --><!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"})
        code = push_wp.main(["--data-dir", str(data), "--apply", "--yes"], environ={},
                            client_factory=lambda *a: client)
        self.assertEqual(code, 0)
        self.assertFalse((Path(data) / "dataset").exists())


    def test_accept_drift_on_unchanged_page_rebaselines(self):
        # drift seen AND accepted on a page whose planned blocks already
        # match live (the human edit brought the block to what the tool
        # writes): nothing PUTs, but the baseline must still adopt the
        # verified live hashes, or every later --apply refuses again over
        # the very state the owner already accepted.
        data = _update_env(self._tmp.name, UPDATE_MAPPING_YAML,
                           {"implications": [_impl_record("imp-1")]})
        client1 = self._baseline(data)
        state_path = self._state_path(data)
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["imp-r"]["hash"] = "f" * 64     # the baseline says the block moved
        state_path.write_text(json.dumps(state), encoding="utf-8")
        client2 = _fixtures.FakeClient(pages={102: client1.pages[102]})
        code, out, err = self._run(data, client2, ("--apply", "--yes", "--accept-drift"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(client2.puts, [])    # planned == live: nothing to write
        self.assertEqual(json.loads(out)["drift"]["status"], "drift_accepted")
        # the accepted drift re-baselined: the next default run sees none
        client3 = _fixtures.FakeClient(pages={102: client2.pages[102]})
        code, out, err = self._run(data, client3, ("--apply", "--yes"))
        self.assertEqual(code, 0, "the accepted drift was never re-baselined:\n" + out + err)
        self.assertEqual(json.loads(out)["drift"]["status"], "baselined")

    def test_corrupt_state_named_failure_not_traceback(self):
        # R35 (plan 3): load_state is called AFTER main()'s try/except
        # closed - a corrupt baseline raised WpSyncError uncaught (a
        # traceback instead of the contract's named ERREUR / exit 1). The
        # refusal must name the file and stop before any request.
        data = _update_env(self._tmp.name, UPDATE_MAPPING_YAML,
                           {"implications": [_impl_record("imp-1")]})
        self._baseline(data)
        state_path = self._state_path(data)
        state_path.write_text("{not json {{{", encoding="utf-8")
        client = _fixtures.FakeClient(pages={102: SCAFFOLD_102})
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = push_wp.main(["--data-dir", str(data), "--json"] + self.t
                                + ["--apply", "--yes"],
                                environ={}, client_factory=lambda *a: client)
        self.assertEqual(code, 1, out.getvalue() + err.getvalue())   # a failure (exit 1), not a crash
        self.assertIn("ERREUR", err.getvalue())
        self.assertIn("state.json", err.getvalue())
        self.assertEqual(client.gets, [])                # stopped before any request

    def test_migration_push_unaffected_by_corrupt_state(self):
        # the cv-only path never reads state.json: the same corrupt file
        # stays nobody's business (acceptance: migration unchanged).
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = make_data_dir(tmp.name, {})
        _write_mapping(data, [_one_financement_entry(201)])
        _write_cv(data, {"financement": [grant()]})
        (Path(data) / "dataset").mkdir()
        (Path(data) / "dataset" / "state.json").write_text("{not json {{{", encoding="utf-8")
        client = _fixtures.FakeClient(
            pages={201: "<!-- cvsync:fin-r --><!-- /cvsync:fin-r --><!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"})
        code = push_wp.main(["--data-dir", str(data), "--apply", "--yes"], environ={},
                            client_factory=lambda *a: client)
        self.assertEqual(code, 0)
        self.assertTrue(client.puts)


class TestScanCoversCvBlocks(unittest.TestCase):
    # R35 (plan 3): push scans EVERY planned block; preview scanned only
    # the dataset-sourced entries' renders. A withheld value riding into a
    # cv-sourced split block (mixed mappings are legal - plan 2) then
    # passed preview and died at push - once more the S2-A divergence, in
    # the safe direction but still a divergence between the same check
    # run twice. Both entrypoints must refuse on the same row.

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_withheld_value_in_cv_block_refused_by_both(self):
        HIDDEN = "Rapport Confidentiel Theta Six"
        MIXED = (
            "site: https://portfolio.example.org/researcher\n"
            "ref_year: 2026\nrecent_window: 6\n"
            'recent_label: "{window} dernieres annees"\n'
            "excluded_funding_statuses: []\n"
            "entries:\n"
            "  - cv_path: implications\n    page_id: 102\n    mode: split\n"
            "    renderer: implications\n    source: dataset\n"
            "    recent_marker: imp-r\n    history_marker: imp-h\n"
            "  - cv_path: financement\n    page_id: 101\n    mode: split\n"
            "    renderer: financement\n"
            "    recent_marker: fin-r\n    history_marker: fin-h\n")
        types = {
            "implications": [_impl_record("imp-visible", "Comite Visible Unique")],
            "phq": [{"id": "stu-hidden", "etudiant": "Doe, Jayne",
                     "type_diplome": "Msc", "statut": "Valide", "debut": "2020-09",
                     "fin": "", "role": "Examinateur Externe",
                     "titre_projet": HIDDEN, "publish": False}],
        }
        cv = {"financement": [grant(titre=HIDDEN)]}
        data = _update_env(self._tmp.name, MIXED, types)
        (data / "cihr.json").write_text(json.dumps(cv, ensure_ascii=False),
                                         encoding="utf-8")
        scaffold = {102: SCAFFOLD_102,
                    101: "<!-- cvsync:fin-r --><!-- /cvsync:fin-r -->"
                         "<!-- cvsync:fin-h --><!-- /cvsync:fin-h -->"}
        client = _fixtures.FakeClient(pages=dict(scaffold))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code_push = push_wp.main(["--data-dir", str(data), "--json"], environ={},
                                     client_factory=lambda *a: client)
        self.assertEqual(code_push, 2, out.getvalue() + err.getvalue())
        self.assertEqual(client.gets, [])
        out2, err2 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
            code_prev = preview.main(["--data-dir", str(data), "--json"], environ={})
        self.assertEqual(
            code_prev, 2,
            "preview passed a leak push refused - divergence (S2-A class)")
        blob = (out.getvalue() + err.getvalue() + out2.getvalue() + err2.getvalue())
        self.assertNotIn(HIDDEN, blob)                     # ids/fields/locations only
        self.assertIn("stu-hidden:titre_projet", blob)
        self.assertIn("101 [financement:recent]", err.getvalue())   # the cv block named as location
        push_lines = [l for l in err.getvalue().splitlines() if l.startswith("FUITE :")]
        prev_lines = [l for l in err2.getvalue().splitlines() if l.startswith("FUITE :")]
        self.assertEqual(push_lines, prev_lines)


class TestBlockHash(unittest.TestCase):
    def test_stable_normalized_differing(self):
        h1 = dataset.block_hash("  <p>a</p>  ")
        self.assertEqual(h1, dataset.block_hash("<p>a</p>\n"))          # strip + CRLF
        self.assertNotEqual(h1, dataset.block_hash("<p>a</p> <p>b</p>"))
        self.assertEqual(len(h1), 64)

    def test_state_round_trip_contains_no_html(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = make_data_dir(tmp.name, {})
        self.assertIsNone(dataset.load_state(data))                     # absent: not an error
        dataset.save_state({"m": {"hash": dataset.block_hash("<p>x</p>"),
                                  "pushed_on": "2026-06-01"}}, data)
        loaded = dataset.load_state(data)
        self.assertEqual(list(loaded), ["m"])
        self.assertNotIn("<p>", json.dumps(loaded))                     # never the content


if __name__ == "__main__":
    unittest.main()
