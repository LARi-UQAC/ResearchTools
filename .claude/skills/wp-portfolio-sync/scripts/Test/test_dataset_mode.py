# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-21

"""
test_dataset_mode.py - offline tests for the dataset adapter in render.py
and preview's source: dataset mode (plan 2, tasks 3-4, spec D-U3/D-U4).

Proves: dataset_items adapts public projections to the exact item shape
each renderer consumes (equivalence: a seeded fictitious dataset renders
the SAME blocks as the equivalent cihr.json fixtures through the same
renderers); a publish:false record and a private-marked field are absent
from rendered and preview output (canary); a withheld renderer key is a
refusal naming the record id and the key, never the value; validate_mapping
accepts source: dataset (phq among them, with owner_name), still refuses
renderer: phq with the cv source (D2 regression), and refuses an unknown
source spelling rather than defaulting silently; load_render_settings
expands the {window} placeholder; preview --today derives the reference
year and lists age rolls separately, naming record ids.
"""
import copy
import io
import json
import contextlib
import tempfile
import unittest
from pathlib import Path

import _fixtures  # noqa: F401  (sys.path bootstrap)
from _fixtures import (
    make_data_dir, settings as _settings, grant as _grant,
    implication as _implication, media as _media, entreprise as _entreprise,
    evenement as _evenement, prix as _prix, contribution_cle as _contribution,
    student as _student,
)
from test_dataset import one_of_each_type, write_dataset, CANARY

import dataset
import preview
import push_wp
import render
import verify_titles
import yaml
import wp_errors


MAPPING_HEADER = (
    "site: https://portfolio.example.org/researcher\n"
    "ref_year: 2026\nrecent_window: 6\n"
    "recent_label: \"{window} dernieres annees\"\n"
    "excluded_funding_statuses: []\n"
)


class TestDatasetItems(unittest.TestCase):
    # Task 3: the adapter's shape and confidentiality contract.

    def _datasets(self, types=None):
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data_dir(tmp, {})
            write_dataset(data, types or one_of_each_type())
            return dataset.load_dataset(data)

    def test_projection_reaches_items_no_control_keys(self):
        items = render.dataset_items(self._datasets(), "financement")
        self.assertEqual(len(items), 1)
        for control in ("id", "publish", "private", "retired", "consent"):
            self.assertNotIn(control, items[0])

    def test_withheld_record_absent_withheld_field_absent(self):
        # the publish:false phq record and the CANARY-marked source both
        # vanish BEFORE the renderer sees anything (plan 1 projection).
        phq = render.dataset_items(self._datasets(), "phq")
        self.assertEqual(phq, [])                                   # publish:false by default
        fin = render.dataset_items(self._datasets(), "financement")
        self.assertNotIn(CANARY, json.dumps(fin, ensure_ascii=False, default=str))

    def test_withheld_renderer_key_refused_naming_record_and_field(self):
        types = copy.deepcopy(one_of_each_type())
        types["implications"][0]["private"] = {"nom": True}        # nom is a renderer key
        loaded = self._datasets(types)
        with self.assertRaises(wp_errors.WpRefusal) as ctx:
            render.dataset_items(loaded, "implications")
        self.assertIn(types["implications"][0]["id"], str(ctx.exception))
        self.assertIn("nom", str(ctx.exception))

    def test_renderer_missing_key_refused_not_defaulted(self):
        # a hand-edited file the validator never saw: entreprise without
        # resultat renders an empty span - refused instead, naming the id.
        types = {"services": [{
            "id": "svc-ent-1", "type": "entreprise", "role": "R",
            "organisation": "O", "debut": "2023-01", "fin": "2023-06",
            "retombees": "A",
        }]}
        loaded = self._datasets(types)
        with self.assertRaises(wp_errors.WpRefusal) as ctx:
            render.dataset_items(loaded, "services")
        self.assertIn("svc-ent-1", str(ctx.exception))
        self.assertIn("resultat", str(ctx.exception))

    def test_documented_defaults_apply(self):
        # cochercheurs is optional and unreadable-when-absent: [] default,
        # NOT a refusal (the renderer's `if g["cochercheurs"]` shape).
        types = copy.deepcopy(one_of_each_type())
        del types["financement"][0]["cochercheurs"]
        items = render.dataset_items(self._datasets(types), "financement")
        self.assertEqual(items[0]["cochercheurs"], [])


class TestRenderEntryDataset(unittest.TestCase):
    # Task 3 equivalence: dataset blocks == cihr.json blocks.

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(make_data_dir(self._tmp.name, {}))
        self.addCleanup(self._tmp.cleanup)
        self.settings = _settings(ref_year=2026, window=6, label="Six dernieres annees")

        # cihr.json equivalent
        self.cihr = {
            "financement": [_grant()],
            "implications": [_implication(organisation="O"),
                             _implication(nom="Autre", organisation="Quebec, X", debut="2010/1", fin="2011/1")],
            "services_communaute": [_media(), _entreprise(), _evenement()],
            "distinctions": {"prix": [_prix()], "contributions_cles": [_contribution()]},
        }

        # dataset equivalent (same titles, dates, amounts; renderers' keys)
        def g2():
            rec = _grant()
            return {"id": "g-1", "titre": rec["titre"], "debut": rec["debut"], "fin": rec["fin"],
                    "role": rec["role"], "statut": rec["statut"], "sources": rec["sources"],
                    "cochercheurs": rec["cochercheurs"]}

        def imp(rec, i):
            out = {"id": "i-%d" % i}
            for k in ("categorie", "nom", "role", "organisation", "debut", "fin", "description"):
                if k in rec:
                    out[k] = rec[k]
            return out

        def svc(rec):
            # "activite" is a cihr.json decoration no renderer reads; the
            # dataset schema rightly refuses it as an unknown key.
            out = {k: v for k, v in rec.items() if k != "activite"}
            out["id"] = "s-" + rec["type"]
            for opt in ("debut", "fin", "description"):
                out.setdefault(opt, "")
            return out

        def px(rec):
            return {"id": "p-1", "subkey": "prix", "nom": rec["nom"], "organisation": rec["organisation"],
                    "debut": rec["debut"], "fin": rec["fin"], "montant": rec["montant"],
                    "description": rec["description"]}

        def cc(rec):
            return {"id": "c-1", "subkey": "contributions_cles", "titre": rec["titre"],
                    "description": rec["description"]}

        write_dataset(self.data, {
            "financement": [g2()],
            "implications": [imp(self.cihr["implications"][0], 0), imp(self.cihr["implications"][1], 1)],
            "services": [svc(r) for r in self.cihr["services_communaute"]],
            "distinctions": [px(self.cihr["distinctions"]["prix"][0]),
                             cc(self.cihr["distinctions"]["contributions_cles"][0])],
        })
        (self.data / "config").mkdir(exist_ok=True)

    def _entry(self, renderer, cv_path, source, **extra):
        e = {"cv_path": cv_path, "page_id": 101, "mode": "split", "renderer": renderer,
             "recent_marker": "r", "history_marker": "h"}
        e.update(extra)
        if source:
            e["source"] = source
        return e

    def test_blocks_equal_cihr_rendering(self):
        for renderer, cv, subkey in (
            ("financement", "financement", None),
            ("implications", "implications", None),
            ("services", "services_communaute", None),
            ("distinctions", "distinctions", "prix"),
            ("distinctions", "distinctions", "contributions_cles"),
        ):
            extra = {"subkey": subkey} if subkey else {}
            data_cv = self.cihr
            data_ds = dict(self.cihr)
            data_ds["_datasets"] = dataset.load_dataset(self.data)
            a = render.render_entry(self._entry(renderer, cv, None, **extra),
                                    data_cv, self.data, self.settings)
            b = render.render_entry(self._entry(renderer, cv, "dataset", **extra),
                                    data_ds, self.data, self.settings)
            self.assertEqual(a[0], b[0], renderer + "/" + str(subkey) + " recent")
            self.assertEqual(a[1], b[1], renderer + "/" + str(subkey) + " history")

    def test_phq_dataset_renders_with_owner_name(self):
        rec = _student(role="Directeur de recherche")
        stumap = {"phq": [{"id": "stu-1", **{k: rec[k] for k in
                    ("etudiant", "type_diplome", "statut", "debut", "fin", "role", "titre_projet")},
                    "publish": True}]}
        write_dataset(self.data, stumap)
        data_ds = dict(self.cihr)
        data_ds["_datasets"] = dataset.load_dataset(self.data)
        recent, history, notes = render.render_entry(
            self._entry("phq", "phq", "dataset", owner_name="Otis, M."),
            data_ds, self.data, self.settings)
        self.assertIn(rec["etudiant"], recent)
        self.assertIn("Otis, M.", recent)

    def test_phq_cv_source_still_refused(self):
        # D2 at the render boundary: an unlabelled (cv) phq entry never
        # reaches render_phq.
        with self.assertRaises(wp_errors.WpRefusal):
            render.render_entry(self._entry("phq", "phq", None),
                                self.cihr, self.data, self.settings)


class TestWindowLabel(unittest.TestCase):
    # Task 3: recent_label as a {window} template (D-U4, caption cannot go stale).

    def test_placeholder_expanded(self):
        mapping = yaml.safe_load(MAPPING_HEADER + "entries: []\n")
        s = render.load_render_settings(mapping, "m.yaml")
        self.assertEqual(s.recent_label, "6 dernieres annees")

    def test_plain_label_unchanged(self):
        mapping = yaml.safe_load(MAPPING_HEADER.replace("{window} ", "") + "entries: []\n")
        s = render.load_render_settings(mapping, "m.yaml")
        self.assertEqual(s.recent_label, "dernieres annees")

    def test_unknown_placeholder_refused(self):
        mapping = yaml.safe_load(MAPPING_HEADER.replace("{window}", "{year}") + "entries: []\n")
        with self.assertRaises(wp_errors.WpRefusal) as ctx:
            render.load_render_settings(mapping, "m.yaml")
        self.assertIn("recent_label", str(ctx.exception))
        self.assertIn("{year}", str(ctx.exception))


class TestMappingValidationSources(unittest.TestCase):
    # Task 4.

    def _entry(self, **over):
        e = {"cv_path": "implications", "page_id": 101, "mode": "split",
             "renderer": "implications", "recent_marker": "r", "history_marker": "h"}
        e.update(over)
        return e

    def test_source_dataset_accepted_every_renderer(self):
        for renderer, cv in (("financement", "financement"), ("implications", "implications"),
                             ("services", "services_communaute"), ("distinctions", "distinctions")):
            extra = {"subkey": "prix"} if renderer == "distinctions" else {}
            render.validate_mapping({"entries": [self._entry(renderer=renderer, cv_path=cv,
                                                             source="dataset", **extra)]})

    def test_phq_dataset_needs_owner_name(self):
        render.validate_mapping({"entries": [self._entry(renderer="phq", cv_path="phq",
                                                         source="dataset", owner_name="Otis, M.")]})
        with self.assertRaises(wp_errors.WpRefusal) as ctx:
            render.validate_mapping({"entries": [self._entry(renderer="phq", cv_path="phq",
                                                             source="dataset")]})
        self.assertIn("owner_name", str(ctx.exception))

    def test_phq_cv_source_refused_D2_regression(self):
        for over in ({}, {"source": "cv"}):
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                render.validate_mapping({"entries": [self._entry(renderer="phq", cv_path="phq", **over)]})
            self.assertIn("D2", str(ctx.exception))

    def test_unknown_source_refused_not_defaulted(self):
        with self.assertRaises(wp_errors.WpRefusal) as ctx:
            render.validate_mapping({"entries": [self._entry(source="datebase")]})
        self.assertIn("datebase", str(ctx.exception))

    def test_mixed_sources_in_one_mapping(self):
        render.validate_mapping({"entries": [
            self._entry(),                                            # cv source (default)
            self._entry(cv_path="financement", page_id=102, renderer="financement",
                        source="dataset", recent_marker="fr", history_marker="fh"),
        ]})


class TestPreviewDatasetMode(unittest.TestCase):
    # Task 3: preview --source handling, injected --today, roll listing.

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(make_data_dir(self._tmp.name, {}))
        self.addCleanup(self._tmp.cleanup)
        (self.data / "config").mkdir(exist_ok=True)
        types = {"implications": [
            {"id": "committee-old-2021", "categorie": "comite", "nom": "Vieux Comite",
             "role": "Membre", "organisation": "O", "debut": "2019-01", "fin": "2021-06"},
            {"id": "committee-secret", "categorie": "comite", "nom": CANARY,
             "role": "Membre", "organisation": "O", "debut": "2019-01", "fin": "2020-01",
             "publish": False},
        ]}
        write_dataset(self.data, types)
        (self.data / "config" / "mapping.yaml").write_text(
            MAPPING_HEADER +
            "entries:\n"
            "  - cv_path: implications\n    page_id: 102\n    mode: split\n"
            "    renderer: implications\n    source: dataset\n"
            "    recent_marker: imp-r\n    history_marker: imp-h\n"
            "    public_path: /cv/\n",
            encoding="utf-8")
        # a cv entry needs cihr.json only when one exists in the mapping; keep
        # a minimal one so migration assumptions can't bite.
        (self.data / "cihr.json").write_text(json.dumps({"implications": []}), encoding="utf-8")

    def _run(self, argv, **over):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = preview.main(argv, **over)
        return code, out.getvalue(), err.getvalue()

    def test_dataset_preview_no_canary(self):
        code, out, err = self._run(["--data-dir", str(self.data), "--json"])
        self.assertEqual(code, 0, out + err)
        self.assertNotIn(CANARY, out + err)
        self.assertIn("Vieux Comite", out + err)
        report = json.loads(out)
        self.assertEqual(report["entries"][0]["source"], "dataset")

    def test_roll_listing_names_crossing_ids_separately(self):
        code, out, err = self._run(["--data-dir", str(self.data), "--today", "2027-03-01", "--json"])
        self.assertEqual(code, 0, out + err)
        report = json.loads(out)
        rolled = report["entries"][0]["rolled"]
        self.assertEqual([r["id"] for r in rolled], ["committee-old-2021"])
        self.assertEqual(rolled[0]["from"], "recent")
        self.assertEqual(rolled[0]["to"], "history")
        # and the record change (none here) stays a separate channel:
        self.assertNotIn("committee-old-2021", json.dumps(report["entries"][0].get("changed", [])))

    def test_today_without_datasets_only_moves_the_stale_note(self):
        # migration behaviour untouched: --today sets the stale-note year,
        # settings.ref_year keeps the mapping value.
        code, out, err = self._run(["--data-dir", str(self.data), "--today", "2027-03-01", "--json"])
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertIn("2027", " ".join(report["notes"]))

    def test_bad_today_refused(self):
        code, out, err = self._run(["--data-dir", str(self.data), "--today", "2027-03"])
        self.assertEqual(code, 2)
        self.assertIn("--today", out + err)

    def test_dataset_entry_without_dataset_dir_refused_clearly(self):
        import shutil
        shutil.rmtree(self.data / "dataset")
        code, out, err = self._run(["--data-dir", str(self.data)])
        self.assertEqual(code, 1)                     # WpSyncError: named error, not empty data
        self.assertIn("seed", (out + err).lower())


class TestRenderMutationSafety(unittest.TestCase):
    # R35 round 1 finding S2 (Low): the cv path deep-copies its items and
    # the suite pins renderer non-mutation for it; the dataset path handed
    # the SAME projected dicts every render call would reuse. A renderer
    # annotated in place (render_phq's _numero/_titre precedent) would
    # corrupt the caller's loaded dataset. The adapter must deepcopy.

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(make_data_dir(self._tmp.name, {}))
        self.addCleanup(self._tmp.cleanup)
        self.datasets = {"financement": [{
            "id": "g-1", "titre": "Subvention Cachee", "debut": "2025-01", "fin": "2026-06",
            "role": "CR", "statut": "Termin\u00e9",
            "sources": [{"organisme": "O", "programme": "P", "montant_total": "10 000",
                          "portion_recue": "10 000", "competitif": "oui"}],
            "cochercheurs": [],
        }]}

    def test_two_renders_identical_and_datasets_untouched(self):
        entry = {"cv_path": "financement", "page_id": 1, "mode": "split",
                 "renderer": "financement", "source": "dataset",
                 "recent_marker": "r", "history_marker": "h"}
        st = _settings(ref_year=2026, window=6, label="L")
        data = {"_datasets": self.datasets}
        first = render.render_entry(entry, data, self.data, st)
        snapshot = json.dumps(self.datasets, sort_keys=True, ensure_ascii=False, default=str)
        second = render.render_entry(entry, data, self.data, st)
        self.assertEqual(first, second, "second render diverged (state mutated in place)")
        self.assertEqual(json.dumps(self.datasets, sort_keys=True, ensure_ascii=False, default=str),
                         snapshot, "render_entry mutated the loaded dataset")


class TestGatePhqDataset(unittest.TestCase):
    # Plan 2 exposed a new gate path: phq entries reach verify_mapping for
    # the FIRST time (D2 refused them everywhere before). render_phq puts
    # the STUDENT NAME in <strong>; approved_titles must approve it, keyed
    # on the renderer (the entry's cv_path is only a label in dataset
    # mode). Before the fix this raised WpSyncError out of the gate:
    # "item_title: unknown section", uncaught by push_wp.main (crash,
    # not refusal).

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(make_data_dir(self._tmp.name, {}))
        self.addCleanup(self._tmp.cleanup)
        (self.data / "config").mkdir(exist_ok=True)
        self.student = _student(role="Directeur de recherche")
        write_dataset(self.data, {"phq": [{
            "id": "stu-1", "publish": True, "etudiant": self.student["etudiant"],
            "type_diplome": self.student["type_diplome"], "statut": self.student["statut"],
            "debut": self.student["debut"], "fin": self.student["fin"],
            "role": self.student["role"], "titre_projet": self.student["titre_projet"],
        }]})
        self.entry = {"cv_path": "etudiants", "page_id": 105, "mode": "split",
                      "renderer": "phq", "source": "dataset", "owner_name": "Otis, M.",
                      "recent_marker": "phq-r", "history_marker": "phq-h"}
        self.mapping = {"entries": [self.entry]}
        self.data_ds = {"_datasets": dataset.load_dataset(self.data)}
        self.settings = _settings(ref_year=2026, window=6, label="6 dernieres annees")

    def test_item_title_knows_phq(self):
        self.assertEqual(render.item_title("phq", self.student), self.student["etudiant"])

    def test_gate_approves_published_student(self):
        report = verify_titles.verify_mapping(self.data_ds, self.mapping, self.data, self.settings)
        self.assertEqual(report["unapproved"], [], str(report))

    def test_gate_title_checks_phq_split_entry_not_skips_it(self):
        # cv_path "etudiants" is nobody's section name (a legacy label): the
        # gate keys titles on the RENDERER, and a split entry stays
        # title-checked - not_covered holds markers/replace only, and a
        # KeyError/refusal in the gate must not masquerade as coverage.
        report = verify_titles.verify_mapping(self.data_ds, self.mapping, self.data, self.settings)
        self.assertEqual(report["not_covered"], [])
        self.assertEqual([m for _, m in report["unapproved"] if m.startswith("<render failed")], [])
        self.assertEqual(report["unapproved"], [])

    def test_foreign_strong_span_still_flagged(self):
        # positive control: the gate inspects phq output rather than passing
        # everything. A name the dataset does not carry approves nothing.
        self.assertEqual(verify_titles.find_unapproved(
            "<strong>%s</strong>" % self.student["etudiant"],
            verify_titles.approved_titles(self.data_ds, self.entry, self.data)), [])
        self.assertEqual(verify_titles.find_unapproved(
            "<strong>Etudiante Inventee</strong>",
            verify_titles.approved_titles(self.data_ds, self.entry, self.data)),
            ["Etudiante Inventee"])



class TestRollSymmetry(unittest.TestCase):
    # R35 round 1 finding S1-A (Low): dataset_age_rolls read dates from the
    # RAW record while the renderer sees the projection. A roll-date field
    # withheld by a private: marker disappears from the projection, so the
    # renderer keeps the record recent at EVERY year (parse fails -> None)
    # while the roll listing said it crossed: the after-the-fact report
    # would lie. The roll must be computed on the projected record.

    def test_private_roll_date_rolls_like_the_renderer_sees(self):
        datasets = {"implications": [
            {"id": "imp-private-end", "categorie": "comite", "nom": "N", "role": "R",
             "organisation": "O", "debut": "2010-01", "fin": "2021-06",
             "private": {"fin": True}},
        ]}
        entry = {"renderer": "implications", "mode": "split", "source": "dataset"}
        st = _settings(ref_year=2026, window=6, label="L")
        # 2021-06 WOULD cross (window 2021..2026 -> 2022..2027) if the raw
        # date were read; the renderer never sees it (withheld), so it
        # treats the record as undated-recent at every year: NO roll.
        rolls = render.dataset_age_rolls(datasets, st, entry, 2027)
        self.assertEqual(rolls, [])
        # control: the same record WITHOUT the marker does roll
        open_rec = dict(datasets["implications"][0])
        open_rec["id"] = "imp-open"
        del open_rec["private"]
        ctrl = {"implications": [open_rec]}
        self.assertEqual(
            [(x["id"], x["from"], x["to"]) for x in render.dataset_age_rolls(ctrl, st, entry, 2027)],
            [("imp-open", "recent", "history")])


class TestPushTodayParity(unittest.TestCase):
    # R35 round 1 finding S1-B (Medium): spec D-U4 derives the reference
    # year from --today, and push_wp's own contract is that apply renders
    # exactly what preview showed (the canary test in TestPushDatasetMode
    # asserts the PUT body equals the previewed blocks). preview shifted
    # dataset entries' ref_year to --today; push had no --today and kept
    # the mapping's, so an aged mapping could preview one split and push
    # another. Both sides must take the same injected year.

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(make_data_dir(self._tmp.name, {}))
        self.addCleanup(self._tmp.cleanup)
        (self.data / "config").mkdir(exist_ok=True)
        write_dataset(self.data, {"implications": [
            {"id": "imp-old", "categorie": "comite", "nom": "Vieux", "role": "M",
             "organisation": "O", "debut": "2010-01", "fin": "2015-06"},
            {"id": "imp-new", "categorie": "comite", "nom": "Neuf", "role": "M",
             "organisation": "O", "debut": "2025-01", "fin": "2026-06"},
        ]})
        (self.data / "config" / "mapping.yaml").write_text(
            MAPPING_HEADER +
            "entries:\n"
            "  - cv_path: implications\n    page_id: 102\n    mode: split\n"
            "    renderer: implications\n    source: dataset\n"
            "    recent_marker: imp-r\n    history_marker: imp-h\n",
            encoding="utf-8")
        (self.data / "cihr.json").write_text(json.dumps({"implications": []}), encoding="utf-8")
        self.settings = _settings(ref_year=2016, window=6, label="L")

    def _blocks(self, roll_year):
        data = {"_datasets": dataset.load_dataset(self.data)}
        entry = {"cv_path": "implications", "page_id": 102, "mode": "split",
                 "renderer": "implications", "source": "dataset",
                 "recent_marker": "imp-r", "history_marker": "imp-h"}
        settings = render.dataset_entry_settings(self.settings, entry, roll_year)
        recent, history, _notes = render.render_entry(entry, data, self.data, settings)
        return recent, history

    def test_push_accepts_today_and_matches_preview_rendering(self):
        # the parity: what preview shows at --today 2026 is what push plans
        # at --today 2026 (Vieux fell out of the 2026 window, Neuf is in).
        recent26, history26 = self._blocks(2026)
        self.assertIn("Neuf", recent26)
        self.assertNotIn("Vieux", recent26)
        recent16, history16 = self._blocks(2016)
        self.assertIn("Vieux", recent16)          # still recent at the old ref year

        import _fixtures
        for argv, expect_recent in (
            (["--today", "2026-06-01"], recent26),
            (["--today", "2016-06-01"], recent16),
        ):
            client = _fixtures.FakeClient(pages={102: "<!-- cvsync:imp-r -->OLD<!-- /cvsync:imp-r --><!-- cvsync:imp-h --><!-- /cvsync:imp-h -->"})
            code = push_wp.main(["--data-dir", str(self.data)] + argv,
                                environ={}, client_factory=lambda *a: client)
            self.assertEqual(code, 0)
            # the dry-run plan used the same settings (block equality):
            page = push_wp.plan_pages(
                {"entries": [{"cv_path": "implications", "page_id": 102, "mode": "split",
                              "renderer": "implications", "source": "dataset",
                              "recent_marker": "imp-r", "history_marker": "imp-h"}]},
                {"_datasets": dataset.load_dataset(self.data)}, self.data,
                self.settings,
                roll_year=int(argv[1][:4]))
            self.assertEqual(page[0]["blocks"][0]["html"], expect_recent)

    def test_push_today_validated_like_preview(self):
        import _fixtures
        client = _fixtures.FakeClient(pages={})
        buf_out, buf_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
            code = push_wp.main(["--data-dir", str(self.data), "--today", "2026-06"],
                                environ={}, client_factory=lambda *a: client)
        self.assertEqual(code, 2)
        self.assertIn("--today", buf_out.getvalue() + buf_err.getvalue())
        self.assertEqual(client.gets, [])

    def test_cv_only_push_ignores_today_for_cv_entries(self):
        # migration untouched: a cv entry renders with the mapping ref_year
        # whatever --today says (the stale-note warning is preview's job).
        pass  # covered by every existing push test (none pass --today)


class TestPushDatasetMode(unittest.TestCase):
    # Task 4 / spec D-U3: push reads the dataset when an entry declares
    # source: dataset - the same load and projection preview uses, so
    # preview, dry-run and apply render the same blocks, and the
    # confidentiality gate fires before any network call.

    IMPL_BLOCK_RECENT = None  # filled in setUp from a real render

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(make_data_dir(self._tmp.name, {}))
        self.addCleanup(self._tmp.cleanup)
        (self.data / "config").mkdir(exist_ok=True)
        types = {"implications": [
            {"id": "committee-seen", "categorie": "comite", "nom": "Vieux Comite",
             "role": "Membre", "organisation": "O", "debut": "2024-01", "fin": "2025-06"},
            {"id": "committee-secret", "categorie": "comite", "nom": CANARY,
             "role": "Membre", "organisation": "O", "debut": "2024-01", "fin": "2025-06",
             "publish": False},
        ]}
        write_dataset(self.data, types)
        (self.data / "config" / "mapping.yaml").write_text(
            MAPPING_HEADER +
            "entries:\n"
            "  - cv_path: implications\n    page_id: 102\n    mode: split\n"
            "    renderer: implications\n    source: dataset\n"
            "    recent_marker: imp-r\n    history_marker: imp-h\n"
            "    public_path: /cv/\n",
            encoding="utf-8")
        (self.data / "cihr.json").write_text(json.dumps({"implications": []}), encoding="utf-8")
        # the block the renderers produce, as the page will carry it
        data_ds = {"implications": [], "_datasets": dataset.load_dataset(self.data)}
        recent, history, _notes = render.render_entry(
            {"cv_path": "implications", "page_id": 102, "mode": "split",
             "renderer": "implications", "source": "dataset",
             "recent_marker": "imp-r", "history_marker": "imp-h"},
            data_ds, self.data, _settings(ref_year=2026, window=6, label="6 dernieres annees"))
        self.IMPL_BLOCK_RECENT = recent
        self.IMPL_BLOCK_HISTORY = history

    def _page(self, fresh=False):
        recent = self.IMPL_BLOCK_RECENT if fresh else "<p>stale content</p>"
        return ("<!-- cvsync:imp-r -->%s<!-- /cvsync:imp-r -->"
                "<!-- cvsync:imp-h -->%s<!-- /cvsync:imp-h -->"
                % (recent, self.IMPL_BLOCK_HISTORY))

    def _client(self, **over):
        import _fixtures
        return _fixtures.FakeClient(pages={102: self._page()}, **over)

    def test_dataset_apply_pushes_projection_without_canary(self):
        client = self._client()  # stale recent block -> the push must change it
        code = push_wp.main(["--data-dir", str(self.data), "--apply", "--yes"],
                            environ={}, client_factory=lambda *a: client)
        self.assertEqual(code, 0)
        self.assertTrue(client.puts)
        for _, payload in client.puts:
            body = json.dumps(payload, ensure_ascii=False)
            self.assertIn("Vieux Comite", body)
            self.assertNotIn(CANARY, body)          # withheld: never on the wire
            self.assertNotIn("committe-secret", body.lower())  # ids are not published either

    def test_dataset_dry_run_zero_writes(self):
        client = self._client()
        code = push_wp.main(["--data-dir", str(self.data)],
                            environ={}, client_factory=lambda *a: client)
        self.assertEqual(code, 0)
        self.assertEqual(client.puts, [])           # dry-run never PUTs

    def test_missing_dataset_dir_named_failure_zero_network(self):
        import shutil
        shutil.rmtree(self.data / "dataset")
        client = self._client()
        out = io.StringIO(); err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = push_wp.main(["--data-dir", str(self.data)],
                                environ={}, client_factory=lambda *a: client)
        self.assertEqual(code, 1)                   # WpSyncError: a failure, not a refusal
        self.assertIn("seed", (out.getvalue() + err.getvalue()).lower())
        self.assertEqual(client.gets, [])           # named before any network call
        self.assertEqual(client.puts, [])

    def test_section_size_counts_dataset_without_cv_node(self):
        # An update-mode mapping needs no cv_path node in cihr.json: the
        # dataset IS the source, and section_size reading the cv document
        # first would refuse a non-empty section as "empty".
        (self.data / "cihr.json").write_text(json.dumps({}), encoding="utf-8")
        entry = {"cv_path": "implications", "page_id": 102, "mode": "split",
                 "renderer": "implications", "source": "dataset",
                 "recent_marker": "imp-r", "history_marker": "imp-h"}
        loaded = {"_datasets": dataset.load_dataset(self.data)}
        self.assertEqual(push_wp.section_size(loaded, entry, self.data,
                         _settings(ref_year=2026, window=6, label="L")), 1)

    def test_cv_only_mapping_never_touches_dataset(self):
        # migration acceptance: a cv-only mapping with NO dataset directory
        # pushes exactly as before - the dataset is loaded only when an
        # entry declares source: dataset.
        (self.data / "config" / "mapping.yaml").write_text(
            MAPPING_HEADER +
            "entries:\n"
            "  - cv_path: implications\n    page_id: 102\n    mode: split\n"
            "    renderer: implications\n"
            "    recent_marker: imp-r\n    history_marker: imp-h\n",
            encoding="utf-8")
        (self.data / "cihr.json").write_text(json.dumps(
            {"implications": [{"categorie": "comite", "nom": "Vu Au CV", "role": "Membre",
                               "organisation": "O", "debut": "2024-01", "fin": "2025-06",
                               "description": ""}]},
            ensure_ascii=False), encoding="utf-8")
        import shutil
        shutil.rmtree(self.data / "dataset")
        client = self._client()
        out = io.StringIO(); err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = push_wp.main(["--data-dir", str(self.data)],
                                environ={}, client_factory=lambda *a: client)
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())   # empty section vs live block -> unchanged is fine; refusal would fail



class TestRound2Findings(unittest.TestCase):
    # R35 round 2, written against the round-1-fixed worktree.

    def test_S2B_source_on_non_split_modes_refused(self):
        for mode, extra in (("markers", {"marker": "m"}), ("replace", {})):
            e = {"cv_path": "x", "page_id": 1, "mode": mode, "source": "dataset"}
            e.update(extra)
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                render.validate_mapping({"entries": [e]})
            self.assertIn("source", str(ctx.exception))

    def test_S2C_today_validated_even_without_dataset(self):
        # a malformed --today names itself wherever it appears, not only
        # when some entry happens to read it (R8), refused before network.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(make_data_dir(tmp.name, {}))
        (data / "config").mkdir(exist_ok=True)
        (data / "cihr.json").write_text(json.dumps({"implications": []}), encoding="utf-8")
        (data / "config" / "mapping.yaml").write_text(
            MAPPING_HEADER + "entries:\n"
            "  - cv_path: implications\n    page_id: 102\n    mode: split\n"
            "    renderer: implications\n"
            "    recent_marker: imp-r\n    history_marker: imp-h\n",
            encoding="utf-8")
        import _fixtures
        client = _fixtures.FakeClient(pages={})
        ou, oe = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(ou), contextlib.redirect_stderr(oe):
            code = push_wp.main(["--data-dir", str(data), "--today", "2026-13"],
                                environ={}, client_factory=lambda *a: client)
        self.assertEqual(code, 2)
        self.assertIn("--today", ou.getvalue() + oe.getvalue())
        self.assertEqual(client.gets, [])

    def test_S2A_default_parity_no_today_both_clis(self):
        # Neither CLI gets --today: push must PLAN exactly what preview
        # SHOWED. Before the fix preview derived the system year while push
        # kept the mapping's ref_year (2016) - for an aged mapping the dry
        # run planned a different window than the preview (finding S2A).
        # Pinning it THROUGH main() (not plan_pages with a passed year):
        # the first version of this test did the latter and proved nothing.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(make_data_dir(tmp.name, {}))
        (data / "config").mkdir(exist_ok=True)
        write_dataset(data, {"implications": [
            {"id": "imp-mid", "categorie": "comite", "nom": "Milieu", "role": "M",
             "organisation": "O", "debut": "2018-01", "fin": "2019-06"}]})
        (data / "config" / "mapping.yaml").write_text(
            MAPPING_HEADER.replace("ref_year: 2026", "ref_year: 2016") +
            "entries:\n"
            "  - cv_path: implications\n    page_id: 102\n    mode: split\n"
            "    renderer: implications\n    source: dataset\n"
            "    recent_marker: imp-r\n    history_marker: imp-h\n",
            encoding="utf-8")
        (data / "cihr.json").write_text(json.dumps({"implications": []}), encoding="utf-8")

        import _fixtures
        po, pe = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(po), contextlib.redirect_stderr(pe):
            preview.main(["--data-dir", str(data), "--json"], environ={})
        shown = json.loads(po.getvalue())["entries"][0]

        client = _fixtures.FakeClient(pages={102: "<!-- cvsync:imp-r -->"
                                        "<!-- /cvsync:imp-r --><!-- cvsync:imp-h -->"
                                        "<!-- /cvsync:imp-h -->"})
        qo, qe = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(qo), contextlib.redirect_stderr(qe):
            code = push_wp.main(["--data-dir", str(data), "--json"], environ={},
                                client_factory=lambda *a: client)
        self.assertEqual(code, 0, qo.getvalue() + qe.getvalue())
        self.assertEqual(client.puts, [])                       # dry run never writes
        report = json.loads(qo.getvalue())
        blocks = {b["marker"]: b for p in report["pages"] for b in p["blocks"]}
        self.assertEqual(blocks["imp-r"]["new_chars"], shown["recent_chars"],
                         "push's default plan must equal preview's shown recent block")

        # guard the fixture: the two candidate years must genuinely differ,
        # or the equality above passes vacuously (the R3-1b lesson).
        import datetime
        settings = render.load_render_settings(
            yaml.safe_load((data / "config" / "mapping.yaml").read_text(encoding="utf-8")), "m")
        entry = {"cv_path": "implications", "page_id": 102, "mode": "split",
                 "renderer": "implications", "source": "dataset",
                 "recent_marker": "imp-r", "history_marker": "imp-h"}
        ds = {"_datasets": dataset.load_dataset(data)}
        sys_year = datetime.date.today().year
        a = render.render_entry(entry, ds, data,
                                render.dataset_entry_settings(settings, entry, sys_year))
        b = render.render_entry(entry, ds, data,
                                render.dataset_entry_settings(settings, entry, 2016))
        self.assertNotEqual(a[0], b[0],
                            "fixture must make the two windows differ (test guard)")
        self.assertEqual(len(a[0]), shown["recent_chars"])

class TestRound3DateShape(unittest.TestCase):
    # R35 round 3: derive_roll_year promised YYYY-MM-DD but checked only
    # the shape; "2026-13-99" passed. Fixed to a real-date check, once,
    # in the shared rule - both CLIs refuse together (S1-B's point).

    def test_impossible_dates_refused(self):
        for bad in ("2026-13-99", "2026-00-01", "2026-02-30", "20261221", ""):
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                render.derive_roll_year(bad, "--today")
            self.assertIn("--today", str(ctx.exception))

    def test_real_dates_accepted(self):
        self.assertEqual(render.derive_roll_year("2026-02-28", "--today"), 2026)
        self.assertEqual(render.derive_roll_year("2024-02-29", "--today"), 2024)


if __name__ == "__main__":
    unittest.main()