# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-21

"""
test_update_entry.py - offline tests for update_entry.py (plan 2, spec D-U3).

Proves: validate_record's schema-driven refusals per type (one valid
fictitious record per type passes; a missing required field, a bad date
shape, an unknown status and an unknown key each come back named BY FIELD,
never echoing a value - the same discipline plan 1 set for load and scan);
the update CLI's five operations on the dataset file only (add round-trips
through load_dataset, a duplicate id is refused, update of an unknown id is
refused, retire keeps the record with publish false and a quoted retired
date, publish/unpublish set the flag, --dry-run writes nothing byte for
byte, --record escapes the data dir refused, exit codes 0/2/1).
"""
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import _fixtures  # noqa: F401  (sys.path bootstrap)
from test_dataset import one_of_each_type

import dataset
import update_entry


class TestValidateRecord(unittest.TestCase):
    # Task 1. Every refusal NAMES the field; none echoes a value.

    def test_valid_record_per_type_passes(self):
        for entry_type, records in one_of_each_type().items():
            problems = update_entry.validate_record(records[0], entry_type)
            self.assertEqual(problems, [], "%s: %r" % (entry_type, problems))

    def test_missing_required_field_names_the_field(self):
        record = copy.deepcopy(one_of_each_type()["financement"][0])
        del record["titre"]
        problems = update_entry.validate_record(record, "financement")
        self.assertEqual(len(problems), 1)
        self.assertIn("titre", problems[0])

    def test_bad_date_shape_named_field_not_value(self):
        record = copy.deepcopy(one_of_each_type()["financement"][0])
        record["debut"] = "January 2024"
        problems = update_entry.validate_record(record, "financement")
        self.assertEqual(len(problems), 1)
        self.assertIn("debut", problems[0])
        self.assertNotIn("January", problems[0])

    def test_month_day_and_blank_shapes(self):
        # fin: month-or-blank (ongoing), date: day-or-blank (media)
        ongoing = copy.deepcopy(one_of_each_type()["financement"][0])
        ongoing["fin"] = ""
        self.assertEqual(update_entry.validate_record(ongoing, "financement"), [])
        wrong_len = copy.deepcopy(ongoing)
        wrong_len["fin"] = "2024-13"          # month out of range
        self.assertTrue(any("fin" in p for p in update_entry.validate_record(wrong_len, "financement")))
        media = copy.deepcopy(one_of_each_type()["services"][0])
        bad_day = copy.deepcopy(media)
        bad_day["date"] = "2025-03"           # services.date demands a full day
        self.assertTrue(any("date" in p for p in update_entry.validate_record(bad_day, "services")))
        # phq fin "2024/5" is the renderer's grammar too: accepted, quoted or not
        dated = copy.deepcopy(one_of_each_type()["phq"][0])
        dated["fin"] = "2024/5"
        self.assertEqual(update_entry.validate_record(dated, "phq"), [])

    def test_status_outside_allowed_refused(self):
        record = copy.deepcopy(one_of_each_type()["implications"][0])
        record["categorie"] = "conseil"       # only comite | organisme ship
        problems = update_entry.validate_record(record, "implications")
        self.assertEqual(len(problems), 1)
        self.assertIn("categorie", problems[0])
        self.assertNotIn("conseil", problems[0])

    def test_required_by_type_when_known_otherwise_only_allowed(self):
        # a services record of a KNOWN type demands its per-type fields; an
        # UNKNOWN type is a status refusal, not a cascade of missing-field
        # messages that bury the real problem.
        record = copy.deepcopy(one_of_each_type()["services"][0])
        del record["diffuseur"]
        problems = update_entry.validate_record(record, "services")
        self.assertEqual(len(problems), 1)
        self.assertIn("diffuseur", problems[0])
        wrong = copy.deepcopy(record)
        wrong["type"] = "balado"
        problems = update_entry.validate_record(wrong, "services")
        self.assertFalse(any("diffuseur" in p for p in problems))
        self.assertTrue(any("type" in p for p in problems))

    def test_subkey_required_by_subkey(self):
        cc = {
            "id": "contrib-abc-2024", "subkey": "contributions_cles",
            "titre": "A key contribution", "description": "What it changed",
            "debut": "", "fin": "",
        }
        self.assertEqual(update_entry.validate_record(cc, "distinctions"), [])
        del cc["titre"]
        self.assertTrue(any("titre" in p for p in update_entry.validate_record(cc, "distinctions")))

    def test_unknown_top_key_refused_by_name(self):
        record = copy.deepcopy(one_of_each_type()["implications"][0])
        record["couleur_preferree"] = "bleu"
        problems = update_entry.validate_record(record, "implications")
        self.assertEqual(len(problems), 1)
        self.assertIn("couleur_preferree", problems[0])
        self.assertNotIn("bleu", problems[0])

    def test_nested_unknown_key_refused(self):
        record = copy.deepcopy(one_of_each_type()["financement"][0])
        record["sources"][0]["guichet"] = "interne"
        problems = update_entry.validate_record(record, "financement")
        self.assertEqual(len(problems), 1)
        self.assertIn("guichet", problems[0])

    def test_bad_id_refused_not_echoed(self):
        record = copy.deepcopy(one_of_each_type()["implications"][0])
        record["id"] = "Très Long avec Espaces Et Accentués"
        problems = update_entry.validate_record(record, "implications")
        self.assertEqual(len(problems), 1)
        self.assertIn("id", problems[0])
        self.assertNotIn("Accentués", problems[0])

    def test_control_structures_validated(self):
        record = copy.deepcopy(one_of_each_type()["phq"][0])
        record["retired"] = {"on": "2024-5-1"}
        problems = update_entry.validate_record(record, "phq")
        self.assertTrue(any("retired.on" in p for p in problems))
        record = copy.deepcopy(one_of_each_type()["phq"][0])
        record["retired"] = {"le": "2024-05-01"}
        self.assertTrue(any("retired" in p for p in update_entry.validate_record(record, "phq")))
        record = copy.deepcopy(one_of_each_type()["phq"][0])
        record["consent"] = {"given": "oui", "date": "2024-05-01"}
        self.assertTrue(any("consent.given" in p for p in update_entry.validate_record(record, "phq")))

    def test_publish_must_be_bool_strict(self):
        record = copy.deepcopy(one_of_each_type()["phq"][0])
        record["publish"] = "false"           # the F7 quoted-boolean class
        self.assertTrue(any("publish" in p for p in update_entry.validate_record(record, "phq")))

    def test_non_mapping_record_named(self):
        problems = update_entry.validate_record("just a string", "financement")
        self.assertEqual(len(problems), 1)
        self.assertIn("mapping", problems[0])

    def test_unknown_type_refused(self):
        with self.assertRaises(Exception) as ctx:
            update_entry.validate_record({}, "hobbies")
        self.assertIn("hobbies", str(ctx.exception))


class TestCliOperations(unittest.TestCase):
    # Task 2. add/update/retire/publish/unpublish on the dataset file only.

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(_fixtures.make_data_dir(self._tmp.name, {}))
        self.addCleanup(self._tmp.cleanup)

    def _write(self, name, text):
        p = self.data / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def _run(self, argv, expect_rc=0):
        # Separate buffers: --json puts machine text on stdout and the
        # human REFUS/ERREUR line on stderr (the skill's CLI convention);
        # the returned string joins both so assertions read either channel.
        out, err = io.StringIO(), io.StringIO()
        old_out, old_err = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = out, err
        try:
            rc = update_entry.main(argv)
        finally:
            sys.stdout, sys.stderr = old_out, old_err
        self.assertEqual(rc, expect_rc, out.getvalue() + err.getvalue())
        return out.getvalue() + err.getvalue()

    def _record_file(self, record):
        import yaml
        return self._write("incoming.yaml", yaml.safe_dump(record, allow_unicode=True))

    def test_add_then_load_round_trips(self):
        rec = copy.deepcopy(one_of_each_type()["implications"][0])
        rf = self._record_file(rec)
        self._run(["add", "--type", "implications", "--data-dir", str(self.data),
                   "--record", str(rf.relative_to(self.data)), "--yes"])
        loaded = dataset.load_dataset(self.data)
        self.assertEqual(loaded["implications"], [rec])

    def test_add_duplicate_id_refused(self):
        rec = copy.deepcopy(one_of_each_type()["implications"][0])
        rf = self._record_file(rec)
        self._run(["add", "--type", "implications", "--data-dir", str(self.data),
                   "--record", rf.name, "--yes"])
        before = (self.data / "dataset" / "implications.yaml").read_bytes()
        out = self._run(["add", "--type", "implications", "--data-dir", str(self.data),
                         "--record", rf.name, "--yes"], expect_rc=2)
        self.assertIn("REFUS", out)
        self.assertEqual((self.data / "dataset" / "implications.yaml").read_bytes(), before)

    def test_invalid_record_refused_before_any_write(self):
        rec = copy.deepcopy(one_of_each_type()["implications"][0])
        rec["categorie"] = "conseil"
        rf = self._record_file(rec)
        out = self._run(["add", "--type", "implications", "--data-dir", str(self.data),
                         "--record", rf.name, "--yes"], expect_rc=2)
        self.assertIn("categorie", out)
        self.assertFalse((self.data / "dataset" / "implications.yaml").exists())

    def test_update_merges_partial_by_id(self):
        rec = copy.deepcopy(one_of_each_type()["implications"][0])
        self._run(["add", "--type", "implications", "--data-dir", str(self.data),
                   "--record", self._record_file(rec).name, "--yes"])
        partial = self._record_file({"id": rec["id"], "fin": "2026-12"})
        self._run(["update", "--type", "implications", "--data-dir", str(self.data),
                   "--record", partial.name, "--yes"])
        loaded = dataset.load_dataset(self.data)
        self.assertEqual(loaded["implications"][0]["fin"], "2026-12")
        self.assertEqual(loaded["implications"][0]["nom"], rec["nom"])
        # the id of an existing record is never changed by a partial update
        self.assertEqual(loaded["implications"][0]["id"], rec["id"])

    def test_update_unknown_id_refused(self):
        ghost = self._record_file({"id": "committee-none-9", "fin": "2026-01"})
        out = self._run(["update", "--type", "implications", "--data-dir", str(self.data),
                         "--record", ghost.name, "--yes"], expect_rc=2)
        self.assertIn("committee-none-9", out)

    def test_retire_keeps_record_with_flag_and_quoted_date(self):
        rec = copy.deepcopy(one_of_each_type()["implications"][0])
        self._run(["add", "--type", "implications", "--data-dir", str(self.data),
                   "--record", self._record_file(rec).name, "--yes"])
        self._run(["retire", "--type", "implications", "--data-dir", str(self.data),
                   "--id", rec["id"], "--date", "2026-12-21", "--yes"])
        text = (self.data / "dataset" / "implications.yaml").read_text(encoding="utf-8")
        self.assertIn("'2026-12-21'", text)   # quoted: the N3 YAML-1.1 class
        loaded = dataset.load_dataset(self.data)
        self.assertEqual(len(loaded["implications"]), 1)
        kept = loaded["implications"][0]
        self.assertIs(kept["publish"], False)
        self.assertEqual(kept["retired"], {"on": "2026-12-21"})

    def test_retire_unknown_id_refused_and_bad_date_refused(self):
        out = self._run(["retire", "--type", "implications", "--data-dir", str(self.data),
                         "--id", "committee-none-9", "--date", "2026-12-21", "--yes"], expect_rc=2)
        self.assertIn("committee-none-9", out)
        rec = copy.deepcopy(one_of_each_type()["implications"][0])
        self._run(["add", "--type", "implications", "--data-dir", str(self.data),
                   "--record", self._record_file(rec).name, "--yes"])
        self._run(["retire", "--type", "implications", "--data-dir", str(self.data),
                   "--id", rec["id"], "--date", "2026-12", "--yes"], expect_rc=2)

    def test_publish_unpublish(self):
        rec = copy.deepcopy(one_of_each_type()["phq"][0])   # publish: False already
        self._run(["add", "--type", "phq", "--data-dir", str(self.data),
                   "--record", self._record_file(rec).name, "--yes"])
        self._run(["publish", "--type", "phq", "--data-dir", str(self.data),
                   "--id", rec["id"], "--yes"])
        self.assertIs(dataset.load_dataset(self.data)["phq"][0]["publish"], True)
        self._run(["unpublish", "--type", "phq", "--data-dir", str(self.data),
                   "--id", rec["id"], "--yes"])
        self.assertIs(dataset.load_dataset(self.data)["phq"][0]["publish"], False)

    def test_dry_run_writes_nothing(self):
        rec = copy.deepcopy(one_of_each_type()["implications"][0])
        before_hash = None
        target = self.data / "dataset" / "implications.yaml"
        out = self._run(["add", "--type", "implications", "--data-dir", str(self.data),
                         "--record", self._record_file(rec).name, "--dry-run"])
        self.assertFalse(target.exists())
        self.assertIn("implications", out.lower())
        # an existing file byte-identical after a dry-run update
        self._run(["add", "--type", "implications", "--data-dir", str(self.data),
                   "--record", self._record_file(rec).name, "--yes"])
        before_hash = target.read_bytes()
        partial = self._record_file({"id": rec["id"], "fin": "2099-01"})
        self._run(["update", "--type", "implications", "--data-dir", str(self.data),
                   "--record", partial.name, "--dry-run"])
        self.assertEqual(target.read_bytes(), before_hash)

    def test_yes_required_for_real_writes(self):
        rec = copy.deepcopy(one_of_each_type()["implications"][0])
        rf = self._record_file(rec)
        out = self._run(["add", "--type", "implications", "--data-dir", str(self.data),
                         "--record", rf.name], expect_rc=2)
        self.assertIn("--yes", out)
        self.assertFalse((self.data / "dataset" / "implications.yaml").exists())

    def test_record_path_escaping_data_dir_refused(self):
        outside = Path(self._tmp.name) / "outside.yaml"
        outside.write_text("- {}\n", encoding="utf-8")
        out = self._run(["add", "--type", "implications", "--data-dir", str(self.data),
                         "--record", str(outside), "--yes"], expect_rc=2)
        self.assertIn("outside", out.lower())
        # and the ESCAPE ITSELF must not echo the escaping value: the path
        # name is fine, the DATA never is - add carries no data here anyway.

    def test_json_report_shape(self):
        rec = copy.deepcopy(one_of_each_type()["implications"][0])
        out = self._run(["add", "--type", "implications", "--data-dir", str(self.data),
                         "--record", self._record_file(rec).name, "--yes", "--json"])
        # --json on SUCCESS: stdout carries exactly the report.
        report = json.loads(out.splitlines()[0])
        self.assertEqual(report["operation"], "add")
        self.assertEqual(report["type"], "implications")
        self.assertEqual(report["id"], rec["id"])
        self.assertNotIn("Example University", json.dumps(report))   # no field VALUES in the report
        bad = copy.deepcopy(rec)
        bad["categorie"] = "conseil"
        out = self._run(["add", "--type", "implications", "--data-dir", str(self.data),
                         "--record", self._record_file(bad).name, "--yes", "--json"], expect_rc=2)
        # on refusal too the LAST stdout line is the report (REFUS goes to
        # stderr; "out" above joined both channels for the match asserts).
        stdout_lines = [ln for ln in out.splitlines() if ln.startswith("{")]
        report = json.loads(stdout_lines[-1])
        self.assertEqual(report["exit_code"], 2)
        self.assertIn("error", report)

    def test_unknown_type_cli_refused(self):
        out = self._run(["add", "--type", "hobbies", "--data-dir", str(self.data),
                         "--record", "whatever.yaml", "--yes"], expect_rc=2)
        self.assertIn("hobbies", out)


if __name__ == "__main__":
    unittest.main()