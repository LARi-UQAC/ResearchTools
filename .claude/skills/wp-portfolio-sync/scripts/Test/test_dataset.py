# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-20

"""
test_dataset.py - offline tests for dataset.py (plan 1, spec D-U1/D-U2).

Proves: the schema table loads and covers every field the renderers read;
load_dataset's refusal paths (unknown type file, unknown record key,
duplicate id, malformed YAML, a missing dataset directory, a path escaping
the data dir); public_projection's whitelist behaviour (private keys absent,
publish: false yields None, a phq record without consent still projects -
owner decision 1, consent never gates); scan_for_leaks with a canary value
(detection by id and field with the value echoed nowhere, accent/case
variants caught, short values reported exempt, clean text passes) and the
minimum length read from wp-sync-config.json (R0).
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import _fixtures  # noqa: F401  (sys.path bootstrap)

import dataset
import render
import wp_errors
import yaml

CANARY = "SecretFunderXYZ-918273645"
SHORT_CANARY = "oui"


def one_of_each_type():
    """
    --------------------------------------------------------------------------
    Purpose:
        A fictitious record set, one record per type, shared by the suite.
        Fictitious identities only (R34).
    Inputs:
        none.
    Outputs:
        (dict[str, list[dict]]): type name -> records.
    --------------------------------------------------------------------------
    """
    return {
        "financement": [
            {
                "id": "grant-abc-2024",
                "titre": "Automated feeding robot study",
                "debut": "2024-01",
                "fin": "2027-12",
                "role": "Chercheur principal",
                "statut": "Octroyée",
                "sources": [
                    {
                        "organisme": CANARY,
                        "programme": "Programme fictif",
                        "montant_total": "450000",
                        "portion_recue": "450000",
                        "competitif": "Oui",
                    }
                ],
                "cochercheurs": [{"nom": "Wick, J.", "role": "Co-chercheur"}],
                "private": {"sources": {"organisme": True}},
            }
        ],
        "phq": [
            {
                "id": "student-x-2020",
                "etudiant": "Doe, Jane",
                "type_diplome": "Doctorat",
                "statut": "Terminé",
                "debut": "2020-09",
                "fin": "2024-05",
                "role": "Directeur de recherche",
                "titre_projet": "Path planning for feeding arms",
                "publish": False,
            }
        ],
        "implications": [
            {
                "id": "committee-y-2022",
                "categorie": "comite",
                "nom": "Example committee",
                "role": "Membre",
                "organisation": "Example University",
                "debut": "2022-01",
                "fin": "2025-12",
            }
        ],
        "services": [
            {
                "id": "media-z-2025",
                "type": "media",
                "sujet": "Interview on assistive robotics",
                "diffuseur": "Example Radio",
                "chaine": "Le matin en direct",
                "date": "2025-03-14",
                "private": {"diffuseur": True},
            }
        ],
        "distinctions": [
            {
                "id": "award-w-2023",
                "subkey": "prix",
                "nom": "Example Prize",
                "organisation": "Example Society",
                "debut": "2023-01",
                "fin": "2023-01",
                "montant": "5000",
                "description": "For service to the field",
            }
        ],
    }


def write_dataset(data_dir, types):
    """
    --------------------------------------------------------------------------
    Purpose:
        Write a dataset directory from {type: records}.
    Inputs:
        data_dir (Path): the resolved researcher data folder.
        types (dict[str, list[dict]]): type -> records.
    Outputs:
        none (files under data_dir/dataset).
    --------------------------------------------------------------------------
    """
    root = Path(data_dir) / "dataset"
    root.mkdir(parents=True, exist_ok=True)
    for name, records in types.items():
        (root / ("%s.yaml" % name)).write_text(
            yaml.safe_dump(records, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )


class TestSchema(unittest.TestCase):
    def test_loads_with_all_five_types(self):
        schema = dataset.load_schema()
        self.assertEqual(
            set(schema["types"]),
            {"financement", "phq", "implications", "services", "distinctions"},
        )

    def test_renderer_keys_are_public_fields(self):
        # Drift guard (plan 1 task 1): every key render.py reads for a
        # renderer's items must be in that type's public whitelist, or a
        # dataset-fed renderer would KeyError.
        schema = dataset.load_schema()
        pairs = {
            "financement": ("titre", "debut", "fin", "role", "statut", "sources", "cochercheurs"),
            "phq": render._PHQ_REQUIRED_KEYS,
            "implications": render._IMPLICATIONS_REQUIRED_KEYS,
            "distinctions": ("nom", "organisation", "debut", "fin", "montant", "description", "titre"),
        }
        for name, keys in pairs.items():
            fields = set(schema["types"][name]["required"]) | set(schema["types"][name]["optional"])
            for key in keys:
                self.assertIn(key, fields, "%s: renderer key %r missing from schema" % (name, key))

    def test_services_required_by_type_matches_render_table(self):
        schema = dataset.load_schema()
        self.assertEqual(
            schema["types"]["services"]["required_by_type"],
            {k: list(v) for k, v in render._SERVICES_REQUIRED_KEYS_BY_TYPE.items()},
        )


class TestLoadDataset(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = _fixtures.make_data_dir(tmp, {})
            types = one_of_each_type()
            write_dataset(data, types)
            loaded = dataset.load_dataset(data)
            for name, records in types.items():
                self.assertEqual(loaded[name], records)

    def test_unknown_type_file_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = _fixtures.make_data_dir(tmp, {})
            write_dataset(data, one_of_each_type())
            (Path(data) / "dataset" / "hobbies.yaml").write_text("- id: x\n", encoding="utf-8")
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                dataset.load_dataset(data)
            self.assertIn("hobbies", str(ctx.exception))

    def test_unknown_record_key_refused_naming_the_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = _fixtures.make_data_dir(tmp, {})
            types = one_of_each_type()
            types["implications"][0]["descriptions"] = "typo key content"
            write_dataset(data, types)
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                dataset.load_dataset(data)
            self.assertIn("descriptions", str(ctx.exception))
            self.assertNotIn("typo key content", str(ctx.exception))

    def test_duplicate_id_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = _fixtures.make_data_dir(tmp, {})
            types = one_of_each_type()
            types["implications"].append(copy.deepcopy(types["implications"][0]))
            write_dataset(data, types)
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                dataset.load_dataset(data)
            self.assertIn("committee-y-2022", str(ctx.exception))

    def test_malformed_yaml_is_failure_not_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = _fixtures.make_data_dir(tmp, {})
            write_dataset(data, one_of_each_type())
            (Path(data) / "dataset" / "phq.yaml").write_text("id: [unclosed\n", encoding="utf-8")
            with self.assertRaises(wp_errors.WpSyncError) as ctx:
                dataset.load_dataset(data)
            self.assertNotIsInstance(ctx.exception, wp_errors.WpRefusal)
            self.assertIn("phq.yaml", str(ctx.exception))

    def test_missing_dataset_dir_named_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = _fixtures.make_data_dir(tmp, {})
            with self.assertRaises(wp_errors.WpSyncError) as ctx:
                dataset.load_dataset(data)
            self.assertIn("dataset", str(ctx.exception))

    def test_non_list_document_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = _fixtures.make_data_dir(tmp, {})
            write_dataset(data, one_of_each_type())
            (Path(data) / "dataset" / "services.yaml").write_text("id: not-a-list\n", encoding="utf-8")
            with self.assertRaises(wp_errors.WpRefusal):
                dataset.load_dataset(data)

    def test_override_escaping_data_dir_refused(self):
        # Failure path of the containment contract (R20, R24).
        with tempfile.TemporaryDirectory() as tmp:
            data = _fixtures.make_data_dir(tmp, {})
            outside = str(Path(tmp) / "elsewhere")
            with self.assertRaises(wp_errors.WpRefusal):
                dataset.dataset_root(data, override=outside)


class TestPublicProjection(unittest.TestCase):
    def setUp(self):
        self.schema = dataset.load_schema()

    def test_whitelist_keeps_only_public_fields(self):
        record = one_of_each_type()["financement"][0]
        projected = dataset.public_projection(record, "financement", self.schema)
        self.assertNotIn("private", projected)
        self.assertNotIn(CANARY, json.dumps(projected))
        # The private nested field survives in the dataset but not in the
        # projection: sources keep only their public keys.
        self.assertNotIn("organisme", projected["sources"][0])

    def test_publish_false_yields_none(self):
        record = one_of_each_type()["phq"][0]
        self.assertIsNone(dataset.public_projection(record, "phq", self.schema))

    def test_phq_without_consent_still_projects(self):
        # Owner decision 1 (2026-12-20): consent never gates publication.
        record = {
            "id": "student-new-2026",
            "etudiant": "Rogue, E.",
            "type_diplome": "Ma\u00eetrise avec mémoire",
            "statut": "En cours",
            "debut": "2026-01",
            "fin": "",
            "role": "Directeur de recherche",
            "titre_projet": "Some thesis",
            "publish": True,
        }
        projected = dataset.public_projection(record, "phq", self.schema)
        self.assertIsNotNone(projected)
        self.assertEqual(projected["etudiant"], "Rogue, E.")

    def test_control_keys_absent_from_projection(self):
        record = one_of_each_type()["services"][0]
        projected = dataset.public_projection(record, "services", self.schema)
        for key in self.schema["control_keys"]:
            self.assertNotIn(key, projected)


class TestScanForLeaks(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = _fixtures.make_data_dir(self._tmp.name, {})
        self.types = one_of_each_type()
        write_dataset(self.data, self.types)
        self.dataset = dataset.load_dataset(self.data)
        self.minimum = dataset.scan_minimum()
        self.addCleanup(self._tmp.cleanup)

    def test_canary_detected_without_echoing_the_value(self):
        leaks = dataset.scan_for_leaks(
            {"html": "<p>Funded by %s</p>" % CANARY}, self.dataset, self.minimum
        )
        self.assertEqual(len(leaks), 1)
        leak = leaks[0]
        self.assertEqual(leak.record_id, "grant-abc-2024")
        self.assertEqual(leak.field, "sources[0].organisme")
        self.assertEqual(leak.location, "html")
        rendered = repr(leak) + leak.record_id + leak.field + leak.location
        self.assertNotIn(CANARY, rendered)
        try:
            dataset.require_no_leaks(
                {"html": "<p>%s</p>" % CANARY}, self.dataset, self.minimum
            )
        except wp_errors.WpRefusal as exc:
            self.assertNotIn(CANARY, str(exc))
            self.assertIn("grant-abc-2024", str(exc))
        else:
            self.fail("require_no_leaks must refuse on a canary hit")

    def test_whole_withheld_record_scanned(self):
        withheld = self.types["phq"][0]["etudiant"]
        leaks = dataset.scan_for_leaks({"html": "<td>%s</td>" % withheld}, self.dataset, self.minimum)
        self.assertEqual([lk.record_id for lk in leaks], ["student-x-2020"])

    def test_normalised_variant_detected(self):
        # The canary with its dashes removed and case folded still matches.
        hay = "note: %s" % CANARY.lower().replace("-", "")
        leaks = dataset.scan_for_leaks({"json": hay}, self.dataset, self.minimum)
        self.assertEqual(len(leaks), 1)

    def test_public_record_not_enumerated(self):
        # Only genuinely withheld strings enter private_values: a published
        # record's public fields must not (an over-broad set false-positives
        # the scan on innocent text).
        values = dataset.private_values(self.dataset, dataset.load_schema())
        pairs = {(item.record_id, item.field) for item in values}
        self.assertNotIn(("committee-y-2022", "nom"), pairs)  # public record
        self.assertIn(("grant-abc-2024", "sources[0].organisme"), pairs)  # private-marked
        self.assertIn(("student-x-2020", "etudiant"), pairs)  # publish: false

    def test_short_value_exempt_and_reported(self):
        types = one_of_each_type()
        types["implications"][0]["role"] = SHORT_CANARY
        types["implications"][0]["private"] = {"role": True}
        with tempfile.TemporaryDirectory() as tmp:
            data = _fixtures.make_data_dir(tmp, {})
            write_dataset(data, types)
            loaded = dataset.load_dataset(data)
            result = dataset.scan({"html": "<li>%s membre</li>" % SHORT_CANARY}, loaded, self.minimum)
        self.assertEqual(result.leaks, [])
        self.assertIn(SHORT_CANARY, [item.value for item in result.exempt])

    def test_clean_text_passes(self):
        leaks = dataset.scan_for_leaks({"html": "Nothing withheld here at all."}, self.dataset, self.minimum)
        self.assertEqual(leaks, [])

    def test_minimum_comes_from_config(self):
        self.assertIsInstance(self.minimum, int)
        self.assertGreaterEqual(self.minimum, 1)


class TestReviewRound1Fixes(unittest.TestCase):
    # Each test here was written after the R35 review of the first commit of
    # plan 1 (2026-12-20) and FAILS on that code: F1 nested whitelist, F2
    # fail-open markers, F3 escaped haystack, F4 YAML error echoing content,
    # F5 withheld consent payload, F7 non-bool publish, F8 non-string values,
    # F6 missing schema file, F9c marker echo and describe().

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = _fixtures.make_data_dir(self._tmp.name, {})
        self.schema = dataset.load_schema()
        self.addCleanup(self._tmp.cleanup)

    def test_selective_marker_still_applies_nested_whitelist(self):
        # F1: an unregistered nested key must not ride through a selectively
        # marked nested field into the projection, nor escape the scan.
        record = copy.deepcopy(one_of_each_type()["financement"][0])
        record["sources"][0]["numero_dossier"] = "DOSSIER-CONFIDENTIEL-42"
        write_dataset(self.data, {"financement": [record]})
        with self.assertRaises(wp_errors.WpRefusal) as ctx:  # refused at load
            dataset.load_dataset(self.data, self.schema)
        self.assertIn("numero_dossier", str(ctx.exception))
        self.assertNotIn("DOSSIER-CONFIDENTIEL-42", str(ctx.exception))

    def test_int_marker_fails_closed_in_projection(self):
        # F2: private: {titre: 1} (typo, not true) must refuse, not pass through.
        record = copy.deepcopy(one_of_each_type()["implications"][0])
        record["private"] = {"role": 1}
        with self.assertRaises(wp_errors.WpRefusal):
            dataset.public_projection(record, "implications", self.schema)

    def test_marker_naming_absent_key_refused_by_projection(self):
        record = copy.deepcopy(one_of_each_type()["implications"][0])
        record["private"] = {"description": True}  # record has no description
        with self.assertRaises(wp_errors.WpRefusal):
            dataset.public_projection(record, "implications", self.schema)

    def test_escaped_canary_detected(self):
        # F3: renderers html.escape everything; the scan must see through
        # entity encoding on the haystack side.
        import html as _html

        canary = "O'Brien & Sons-Lab"
        types = {"implications": [{
            "id": "committee-esc-1", "categorie": "comite", "nom": "C",
            "role": "Membre", "organisation": "O", "debut": "2022-01", "fin": "2023-01",
            "description": canary, "private": {"description": True},
        }]}
        write_dataset(self.data, types)
        loaded = dataset.load_dataset(self.data, self.schema)
        escaped_html = "<li>%s</li>" % _html.escape(canary)
        leaks = dataset.scan_for_leaks({"html": escaped_html}, loaded, dataset.scan_minimum())
        self.assertEqual([lk.record_id for lk in leaks], ["committee-esc-1"])

    def test_yaml_error_message_carries_no_content_snippet(self):
        # F4: a broken quote inside a long private string must not echo it.
        secret = "MontantUltraSecret-Xyzzy-1234"
        root = Path(self.data) / "dataset"
        root.mkdir(parents=True, exist_ok=True)
        (root / "services.yaml").write_text(
            '- id: x\n  sujet: "unclosed ' + secret + '\n', encoding="utf-8"
        )
        with self.assertRaises(wp_errors.WpSyncError) as ctx:
            dataset.load_dataset(self.data, self.schema)
        self.assertIn("services.yaml", str(ctx.exception))
        self.assertNotIn(secret, str(ctx.exception))
        self.assertNotIn("unclosed", str(ctx.exception))

    def test_withheld_record_consent_payload_scanned(self):
        # F5: a withheld record's consent.source free text is withheld data.
        types = {"phq": [copy.deepcopy(one_of_each_type()["phq"][0])]}
        types["phq"][0]["consent"] = {"given": True, "date": "2024-01-01", "source": "ConsentForm-Zorro-777"}
        write_dataset(self.data, types)
        loaded = dataset.load_dataset(self.data, self.schema)
        needles = {(item.record_id, item.field): item.value for item in dataset.private_values(loaded, self.schema)}
        self.assertIn(("student-x-2020", "consent.source"), needles)
        leaks = dataset.scan_for_leaks({"html": "<p>ConsentForm-Zorro-777</p>"}, loaded, dataset.scan_minimum())
        self.assertEqual([lk.record_id for lk in leaks], ["student-x-2020"])

    def test_non_bool_publish_refused_by_every_layer(self):
        # F7: publish: "false" (a string) is refused, not read as published,
        # at LOAD (earliest, the strengthened fix), and by the projection and
        # the scan when handed the record directly.
        record = copy.deepcopy(one_of_each_type()["phq"][0])
        record["publish"] = "false"
        write_dataset(self.data, {"phq": [record]})
        with self.assertRaises(wp_errors.WpRefusal):
            dataset.load_dataset(self.data, self.schema)
        with self.assertRaises(wp_errors.WpRefusal):
            dataset.public_projection(record, "phq", self.schema)
        with self.assertRaises(wp_errors.WpRefusal):
            dataset.private_values({"phq": [record]}, self.schema)

    def test_non_string_withheld_value_coerced(self):
        # F8: an unquoted withheld amount still enters the needle set.
        types = {"distinctions": [{
            "id": "award-num-1", "subkey": "prix", "nom": "Prize",
            "organisation": "S", "debut": "2023-01", "fin": "2023-01",
            "montant": 987654321, "description": "d",
            "private": {"montant": True},
        }]}
        write_dataset(self.data, types)
        loaded = dataset.load_dataset(self.data, self.schema)
        values = [item.value for item in dataset.private_values(loaded, self.schema)]
        self.assertIn("987654321", values)

    def test_missing_schema_file_refused_not_traceback(self):
        # F6: a bad install is a refusal naming the file.
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                dataset.load_schema(Path(tmp) / "nowhere.json")
            self.assertIn("nowhere.json", str(ctx.exception))

    def test_bad_marker_message_never_echoes_the_marker_value(self):
        # F9c: a marker whose value is a stray string must not echo it back.
        sneaky = "some-stray-note-content"
        record = copy.deepcopy(one_of_each_type()["implications"][0])
        record["private"] = {"role": sneaky}
        with self.assertRaises(wp_errors.WpRefusal) as ctx:
            dataset.public_projection(record, "implications", self.schema)
        self.assertNotIn(sneaky, str(ctx.exception))

    def test_describe_helpers_carry_no_value(self):
        item = dataset.PrivateValue(record_id="a-1", field="f", value=CANARY)
        self.assertEqual(item.describe(), "a-1:f")
        self.assertNotIn(CANARY, repr(item) + item.describe())
        leak = dataset.Leak(record_id="a-1", field="f", location="html")
        self.assertEqual(leak.describe(), "a-1:f in html")

    def test_dataset_root_override_outside_refused(self):
        # F9a: the containment contract of dataset_root (the CLI path).
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside"
            outside.mkdir()
            with self.assertRaises(wp_errors.WpRefusal):
                dataset.dataset_root(self.data, override=str(outside))

class TestReviewRound2Fixes(unittest.TestCase):
    # Written after R35 round 2 (2026-12-20). The first two FAIL on
    # 548f1661: N1 (a non-mapping nested item loads clean then crashes the
    # projection with a bare AttributeError; a scalar nested value passes
    # the whitelist), N2 (double-escaped content still defeats the scan).

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = _fixtures.make_data_dir(self._tmp.name, {})
        self.schema = dataset.load_schema()
        self.addCleanup(self._tmp.cleanup)

    def test_nested_list_item_not_a_mapping_refused_at_load(self):
        record = copy.deepcopy(one_of_each_type()["financement"][0])
        record["sources"] = ["just a string"]
        write_dataset(self.data, {"financement": [record]})
        with self.assertRaises(wp_errors.WpRefusal) as ctx:
            dataset.load_dataset(self.data, self.schema)
        self.assertIn("sources[0]", str(ctx.exception))
        self.assertNotIn("just a string", str(ctx.exception))

    def test_scalar_under_nested_key_refused_at_load(self):
        record = copy.deepcopy(one_of_each_type()["financement"][0])
        record["sources"] = "hello there"
        write_dataset(self.data, {"financement": [record]})
        with self.assertRaises(wp_errors.WpRefusal) as ctx:
            dataset.load_dataset(self.data, self.schema)
        self.assertIn("sources", str(ctx.exception))

    def test_double_escaped_canary_detected(self):
        import html as _html

        canary = "Grant Office Of The hidden-Hand Fund"
        types = {"implications": [{
            "id": "committee-double-1", "categorie": "comite", "nom": "C",
            "role": "Membre", "organisation": "O", "debut": "2022-01",
            "fin": "2023-01", "description": canary,
            "private": {"description": True},
        }]}
        write_dataset(self.data, types)
        loaded = dataset.load_dataset(self.data, self.schema)
        double = "<li>%s</li>" % _html.escape(_html.escape(canary))
        leaks = dataset.scan_for_leaks({"html": double}, loaded, dataset.scan_minimum())
        self.assertEqual([lk.record_id for lk in leaks], ["committee-double-1"])

if __name__ == "__main__":
    unittest.main()
