# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-22

"""
test_seed_dataset.py - offline tests for the one-time dataset seeding and
its equivalence proof (plan 3, task 4, spec D-U7).

Proves: seed_dataset.py builds dataset/<type>.yaml from cihr.json plus the
*_extra.yaml additions; the seeded dataset renders BYTE-IDENTICAL recent/
history blocks to the migration path it seeds (the proof its refusal text
promises); a hand-corrupted record shows up in the equivalence diff BY ID
and nothing else (F9c: the report never carries a field value); the
overwrite refusal without --yes; writes stay inside --data-dir (R24); the
CLI exits 0/2/1 (R12) and its --json report is machine-readable. Fictitious
data only (R34).
"""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

import _fixtures  # noqa: F401  (sys.path bootstrap)
from _fixtures import make_data_dir, grant, settings as _settings

import yaml

import dataset
import render
import seed_dataset
import wp_errors
from test_dataset import write_dataset


MIGRATION_MAPPING_YAML = (
    "site: https://portfolio.example.org/researcher\n"
    "ref_year: 2026\nrecent_window: 6\n"
    'recent_label: "Six dernieres annees"\n'
    "excluded_funding_statuses: []\n"
    "entries:\n"
    "  - cv_path: implications\n    page_id: 102\n    mode: split\n"
    "    renderer: implications\n"
    "    recent_marker: imp-r\n    history_marker: imp-h\n"
    "  - cv_path: financement\n    page_id: 101\n    mode: split\n"
    "    renderer: financement\n"
    "    recent_marker: fin-r\n    history_marker: fin-h\n"
    "  - cv_path: distinctions\n    page_id: 104\n    mode: split\n"
    "    renderer: distinctions\n    subkey: prix\n"
    "    recent_marker: dist-r\n    history_marker: dist-h\n"
)
UPDATE_MAPPING_YAML = MIGRATION_MAPPING_YAML.replace(
    "    renderer: implications\n", "    renderer: implications\n    source: dataset\n")

# a cihr.json standing in for the migration's parsed CV: two implications
# (one extras-only), one grant, one prix.
CV_DATA = {
    "implications": [
        {"categorie": "comite", "nom": "Comite Du CV", "role": "Membre",
         "organisation": "Org A", "debut": "2024-01", "fin": "2025-06",
         "description": ""},   # the parser always emits it - a real cihr.json shape
    ],
    "financement": [
        grant(titre="Subvention Semee", debut="2024/1", fin="2027/1"),
    ],
    "services_communaute": [
        {"type": "media", "sujet": "Entrevue Semee https://example.org/x",
         "diffuseur": "Emission Fictive", "chaine": "Chaine", "date": "2024/3"},
    ],
    "distinctions": {
        "prix": [{"nom": "Prix Seme", "organisation": "Org B", "debut": "2021/1",
                  "fin": "2024/1", "montant": "", "description": ""}],
        "contributions_cles": [],
    },
}
IMPLICATIONS_EXTRA = [
    {"categorie": "organisme", "nom": "Comite Des Extras", "role": "Membre",
     "organisation": "Org C", "debut": "2010/1", "fin": "2015/1", "description": ""},
]


def _seed_env(tmp, cv=CV_DATA, extras=True):
    """A data dir with cihr.json + extras + both mappings (no dataset yet)."""
    files = {
        "cihr.json": json.dumps(cv, ensure_ascii=False),
        "config/mapping.yaml": MIGRATION_MAPPING_YAML,
        "config/mapping_update.yaml": UPDATE_MAPPING_YAML,
    }
    if extras:
        files["config/implications_extra.yaml"] = yaml.safe_dump(IMPLICATIONS_EXTRA, allow_unicode=True)
    return make_data_dir(tmp, files)


class TestSeedBuild(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data = _seed_env(self._tmp.name)

    def _run(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = seed_dataset.main(["--data-dir", str(self.data)] + list(argv),
                                     environ=os.environ)
        return code, out.getvalue(), err.getvalue()

    def test_seed_writes_all_four_cv_types(self):
        code, out, err = self._run("--yes", "--json")
        self.assertEqual(code, 0, out + err)
        root = self.data / "dataset"
        for name in ("implications", "financement", "services", "distinctions"):
            self.assertTrue((root / ("%s.yaml" % name)).is_file(), name)
        self.assertFalse((root / "phq.yaml").exists())  # nothing seeds phq: the CV never carries it (D2)

    def test_seed_refuses_overwrite_without_yes(self):
        self._run("--yes")  # baseline exists now
        code, out, err = self._run()
        self.assertEqual(code, 2, out + err)
        self.assertIn("--yes", out + err)

    def test_overwrite_yes_replaces(self):
        self._run("--yes")
        (self.data / "dataset" / "implications.yaml").write_text("[]\n", encoding="utf-8")
        code, out, err = self._run("--yes")
        self.assertEqual(code, 0, out + err)

    def test_dry_run_writes_nothing(self):
        code, out, err = self._run("--dry-run", "--json")
        self.assertEqual(code, 0, out + err)
        self.assertFalse((self.data / "dataset").exists())
        report = json.loads(out)
        self.assertTrue(report["dry_run"])

    def test_escapes_outside_data_dir_refused(self):
        code, out, err = self._run("--yes", "--dataset-dir", "../elsewhere")
        self.assertEqual(code, 2)
        self.assertIn("escapes", out + err)

    def test_missing_cihr_refused(self):
        os.remove(self.data / "cihr.json")
        code, out, err = self._run("--yes")
        self.assertEqual(code, 2)

    def test_foreign_type_file_refused_even_with_yes(self):
        # --yes overwrites ONLY the files this seed writes: a type file the
        # seed cannot produce (its cv section is empty) is refused, not
        # orphaned - SKILL.md's promise, pinned.
        cv = json.loads(json.dumps(CV_DATA))
        del cv["services_communaute"][:]
        data = _seed_env(self._tmp.name, cv=cv)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(seed_dataset.main(["--data-dir", str(data), "--yes"]), 0)
        self.assertFalse((self.data_path if hasattr(self, "data_path") else data / "dataset" / "services.yaml").exists())
        (data / "dataset" / "services.yaml").write_text(
            yaml.safe_dump([{"id": "svc-manuel", "type": "media",
                             "sujet": "Entrevue Manuelle", "diffuseur": "D",
                             "chaine": "C", "date": "2024-01"}],
                           allow_unicode=True), encoding="utf-8")
        out2, err2 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
            code = seed_dataset.main(["--data-dir", str(data), "--yes"])
        self.assertEqual(code, 2, out2.getvalue() + err2.getvalue())
        self.assertIn("services.yaml", out2.getvalue() + err2.getvalue())

    def test_phq_input_refused_not_fabricated(self):
        # the seeder knows no phq source: asking for one is a stated
        # refusal (D2's discipline - supervision never comes from the CV).
        with tempfile.TemporaryDirectory() as tmp2:
            d = _seed_env(tmp2)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = seed_dataset.main(["--data-dir", str(d), "--yes", "--include-phq"])
            self.assertEqual(code, 2)
            self.assertIn("phq", (out.getvalue() + err.getvalue()).lower())
            self.assertFalse((Path(d) / "dataset").exists())


class TestRecordIds(unittest.TestCase):
    # A stable, deterministic slug per record: same input -> same ids, and
    # collisions get unique -2/-3 suffixes (D-U1: an id is never reused and
    # ids are never ambiguous).

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def _ids(self, cv):
        data = _seed_env(self._tmp.name, cv=cv)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = seed_dataset.main(["--data-dir", str(data), "--yes"])
        self.assertEqual(code, 0)
        root = Path(data) / "dataset"
        return {f.stem: [r["id"] for r in yaml.safe_load(f.read_text(encoding="utf-8"))]
                for f in sorted(root.glob("*.yaml"))}

    def test_ids_slug_like_and_deterministic(self):
        ids1 = self._ids(CV_DATA)
        ids2 = self._ids(CV_DATA)
        self.assertEqual(ids1, ids2)
        for rid in sum(ids1.values(), []):
            self.assertRegex(rid, dataset.load_schema()["id_pattern"])

    def test_titles_survive_the_slugging(self):
        # the slug must still READ as its title (operators recognise rows),
        # lower-cased, accents folded, words hyphen-connected.
        ids = self._ids(CV_DATA)
        self.assertEqual(ids["implications"][0], "comite-du-cv")
        self.assertEqual(ids["distinctions"][0], "prix-seme")

    def test_collision_appends_suffix(self):
        cv = json.loads(json.dumps(CV_DATA))
        dupe = json.loads(json.dumps(cv["implications"][0]))
        dupe["organisation"] = "Org Z"          # same titre, different row
        cv["implications"].append(dupe)
        ids = self._ids(cv)
        # the extras record of the shared fixture is here too: 2 cv rows + 1 extra
        self.assertEqual(sorted(ids["implications"]),
                         ["comite-des-extras", "comite-du-cv", "comite-du-cv-2"])


class TestEquivalenceProof(unittest.TestCase):
    # D-U7's actual guarantee: the seeded dataset renders the SAME blocks
    # the migration path renders - byte for byte - which is what makes
    # no_baseline acceptable for the first update-mode push.

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data = _seed_env(self._tmp.name)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = seed_dataset.main(["--data-dir", str(self.data), "--yes", "--json",
                                      "--today", "2026-06-01"])
        self.assertEqual(code, 0, err.getvalue())
        self.report = json.loads(out.getvalue())

    def test_lost_dataset_record_named_not_its_sibling(self):
        # The honest diff must name the RIGHT record. Delete one dataset
        # record after seeding (a hand slip, the class of drift D-U7's
        # proof exists to catch): the diff must carry that record's id
        # alone - the widen-honestly branch blaming every id of the entry
        # is honest only when nothing can attribute the row (the seed map
        # does: same input -> same slug -> same id, D-U1).
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            pass
        path = self.data / "dataset" / "implications.yaml"
        records = yaml.safe_load(path.read_text(encoding="utf-8"))
        lost = [r for r in records if r["nom"] == "Comite Des Extras"]
        self.assertEqual(len(lost), 1)                      # fixture guard: the extras record IS seeded
        records = [r for r in records if r["nom"] != "Comite Des Extras"]
        path.write_text(yaml.safe_dump(records, allow_unicode=True), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = seed_dataset.main(["--data-dir", str(self.data), "--check", "--json",
                                      "--today", "2026-06-01"])
        self.assertEqual(code, 1, out.getvalue() + err.getvalue())   # a real difference
        rows = json.loads(out.getvalue())["equivalence"]["diff"]
        self.assertEqual({r["marker"] for r in rows}, {"imp-h"})   # 2010-2015: history side
        ids = {i for r in rows for i in r["ids"]}
        self.assertEqual(ids, {"comite-des-extras"})        # the lost record,
        self.assertNotIn("comite-du-cv", ids)               # not its innocent sibling

    def test_diff_clean_after_seeding(self):
        self.assertEqual(self.report["equivalence"]["status"], "equivalent")
        self.assertEqual(self.report["equivalence"]["diff"], [])

    def test_tampered_record_shows_by_id_only(self):
        # corrupt one seeded record's PUBLIC field on disk; re-diffing (the
        # CLI's --check mode) names the record id and the marker, never a
        # value, and the status flips off "equivalent".
        path = self.data / "dataset" / "implications.yaml"
        records = yaml.safe_load(path.read_text(encoding="utf-8"))
        records[0]["nom"] = "Comite Sabote"
        path.write_text(yaml.safe_dump(records, allow_unicode=True), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = seed_dataset.main(["--data-dir", str(self.data), "--check", "--json",
                                      "--today", "2026-06-01"])
        self.assertEqual(code, 1, out.getvalue() + err.getvalue())   # a failing proof, not a refusal
        report = json.loads(out.getvalue())
        self.assertEqual(report["equivalence"]["status"], "differs")
        rows = report["equivalence"]["diff"]
        self.assertEqual({r["marker"] for r in rows}, {"imp-r"})
        self.assertEqual({i for r in rows for i in r["ids"]}, {"comite-du-cv"})
        self.assertNotIn("Comite Sabote", json.dumps(report, ensure_ascii=False))
        self.assertNotIn("Comite Du CV", json.dumps(report, ensure_ascii=False))

    def test_byte_identical_render_blocks(self):
        # THE acceptance criterion (plan 3 task 4): for every entry, the
        # cv-rendered recent/history equals the dataset-rendered one.
        mapping_cv = yaml.safe_load((self.data / "config" / "mapping.yaml").read_text(encoding="utf-8"))
        mapping_ds = yaml.safe_load((self.data / "config" / "mapping_update.yaml").read_text(encoding="utf-8"))
        for e in mapping_ds["entries"]:
            e["source"] = "dataset"
        data_json = json.loads((self.data / "cihr.json").read_text(encoding="utf-8"))
        settings = render.load_render_settings(mapping_cv, "m")
        ds = dict(data_json, _datasets=dataset.load_dataset(self.data))
        for entry_cv, entry_ds in zip(mapping_cv["entries"], mapping_ds["entries"]):
            a = render.render_entry(entry_cv, data_json, self.data, settings)
            b = render.render_entry(entry_ds, ds, self.data, settings)
            self.assertEqual(a[0], b[0], entry_cv["cv_path"] + " recent")
            self.assertEqual(a[1], b[1], entry_cv["cv_path"] + " history")

    def test_extras_join_the_seeded_file_not_a_second_source(self):
        # the extras record lands INSIDE implications.yaml (exactly one
        # source afterwards: dataset entries never layer extras again).
        recs = yaml.safe_load((self.data / "dataset" / "implications.yaml").read_text(encoding="utf-8"))
        self.assertEqual({r["nom"] for r in recs}, {"Comite Du CV", "Comite Des Extras"})
        # and its old cv-path id survives as the record's id, so a later
        # hand edit of the page shows drift against the SAME baseline.
        self.assertEqual([r["id"] for r in recs], ["comite-du-cv", "comite-des-extras"])


class TestSeededRecordsValidate(unittest.TestCase):
    def test_seeded_files_load_through_the_dataset_loader(self):
        # a seeded file must survive load_dataset (schema-valid: no unknown
        # keys, slugged ids, the renderers' shape kept).
        with tempfile.TemporaryDirectory() as tmp:
            data = _seed_env(tmp)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = seed_dataset.main(["--data-dir", str(data), "--yes"])
            self.assertEqual(code, 0)
            loaded = dataset.load_dataset(data)
            # 1 fin + 2 impl (cv + extras) + 1 svc + 1 prix = 5 seeded records
            self.assertEqual(sum(len(v) for v in loaded.values()), 5)


if __name__ == "__main__":
    unittest.main()
