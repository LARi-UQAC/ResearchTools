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
    # Written after R35 round 2 (2026-12-20). All three FAIL on 548f1661:
    # N1 (a non-mapping nested item loads clean then crashes the projection
    # with a bare AttributeError; a scalar nested value passes the
    # whitelist), N2 (double-escaped content still defeats the scan). The
    # canary below was found VACUOUS by round 3 (2026-12-21, R3-1b): the
    # original "Grant Office Of The hidden-Hand Fund" is identity under
    # html.escape, so escaping it twice left plain text the old code
    # already caught, and its "failed first" claim was false. It was
    # replaced with the &-bearing value, which measurably fails on
    # 548f1661 and passes on the fixed-point code.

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

        canary = "R&D Hidden Hand Fund"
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

class TestReviewRound3Fixes(unittest.TestCase):
    # Written after R35 round 3 (2026-12-21, finding R3-1a). The N2 fix
    # widened only the HAYSTACK (fixed-point unescape) while needles stayed
    # raw, so a withheld value carrying entity-looking text ("Smith &amp;
    # Jones Award", as the CIHR/XML pipeline and hand-pasted web text can
    # produce) no longer meets the single-escaped publication: the OLD
    # (548f1661) single-pass code caught it, 2336c60b misses it. These two
    # tests FAIL on 2336c60b (the regression pin) and pass once the scan
    # searches the needle's resolved form alongside its raw form.

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = _fixtures.make_data_dir(self._tmp.name, {})
        self.schema = dataset.load_schema()
        self.addCleanup(self._tmp.cleanup)

    def _scan_single_escaped(self, canary, record_id):
        import html as _html

        types = {"implications": [{
            "id": record_id, "categorie": "comite", "nom": "C",
            "role": "Membre", "organisation": "O", "debut": "2022-01",
            "fin": "2023-01", "description": canary,
            "private": {"description": True},
        }]}
        write_dataset(self.data, types)
        loaded = dataset.load_dataset(self.data, self.schema)
        rendered = "<li>%s</li>" % _html.escape(canary)
        return dataset.scan_for_leaks({"html": rendered}, loaded, dataset.scan_minimum())

    def test_needle_with_amp_entity_text_single_escape_detected(self):
        leaks = self._scan_single_escaped("Smith &amp; Jones Award", "committee-ent-1")
        self.assertEqual([lk.record_id for lk in leaks], ["committee-ent-1"])

    def test_needle_with_apos_entity_text_single_escape_detected(self):
        leaks = self._scan_single_escaped("O&apos;Brien Chair", "committee-ent-2")
        self.assertEqual([lk.record_id for lk in leaks], ["committee-ent-2"])

    def test_underminimum_residue_caught_at_shallow_depth(self):
        # Round-4 review (finding F1): the R4-1 minimum guard suppressed the
        # value's resolved fold ("&amp; Lab" -> "lab" < 6), but the FIXED-POINT
        # haystack resolves the escaped publication past the raw fold shape
        # too, so neither form met it and the leak passed - a miss against
        # 548f1661. Depth-symmetric matching fixes it: the withheld value is
        # compared at every normalisation depth against the text at every
        # depth, so the shallow occurrence of "&amp; Lab" (raw and
        # single-escaped) is caught while the under-minimum residue "lab"
        # still never accuses innocent text. Fails on the guard version
        # (leaks == []) and on 548f1661 for some shapes; green with the fix.
        leaks = self._scan_single_escaped("&amp; Lab", "committee-f1-1")
        self.assertEqual([lk.record_id for lk in leaks], ["committee-f1-1"])

    def test_symbol_only_value_detects_verbatim_display_not_residue(self):
        # "&amp;amp;" displayed VERBATIM (single-escaped publication) is the
        # withheld string itself - a real leak, not residue noise. The
        # innocent page sharing no alphanumerics stays clean (the old "" /
        # "lab" accusation class R4-1 was written for).
        leaks = self._scan_single_escaped("&amp;amp;", "committee-f1-2")
        self.assertEqual([lk.record_id for lk in leaks], ["committee-f1-2"])
        import html as _html
        types = {"implications": [{
            "id": "committee-f1-3", "categorie": "comite", "nom": "C",
            "role": "Membre", "organisation": "O", "debut": "2022-01",
            "fin": "2023-01", "description": "&amp; Lab",
            "private": {"description": True},
        }]}
        write_dataset(self.data, types)
        loaded = dataset.load_dataset(self.data, self.schema)
        leaks = dataset.scan_for_leaks(
            {"page": "Annual Clinical laboratory report 2023"},
            loaded, dataset.scan_minimum())
        self.assertEqual([lk.record_id for lk in leaks], [])

    def test_shared_fold_reports_every_owning_record(self):
        # Round-4 review (finding F2): two withheld values that normalise to
        # a SHARED fold made needles.setdefault keep only the FIRST owner, so
        # a real leak was attributed to (and masked behind) whichever record
        # loaded first - order-dependent misdirection. Here the plain value B
        # loads first, so its fold claims the shared shape and A's
        # single-escaped publication is reported as B, never as A. After the
        # fix every owner of a matching fold is reported (a conservative
        # superset: at fold level the two values are indistinguishable).
        import html as _html
        types = {"implications": [
            {"id": "committee-f2-b", "categorie": "comite", "nom": "C",
             "role": "Membre", "organisation": "O", "debut": "2022-01",
             "fin": "2023-01", "description": "Smith Jones Award",
             "private": {"description": True}},
            {"id": "committee-f2-a", "categorie": "comite", "nom": "C",
             "role": "Membre", "organisation": "O", "debut": "2022-01",
             "fin": "2023-01", "description": "Smith &amp; Jones Award",
             "private": {"description": True}},
        ]}
        write_dataset(self.data, types)
        loaded = dataset.load_dataset(self.data, self.schema)
        hay = "<li>%s</li>" % _html.escape("Smith &amp; Jones Award")
        leaks = dataset.scan_for_leaks({"page": hay}, loaded, dataset.scan_minimum())
        self.assertIn("committee-f2-a", [lk.record_id for lk in leaks])
    def test_resolved_form_at_or_above_minimum_still_detected(self):
        # The guard must not undo R3-1a: Smith &amp; Jones resolves to
        # "smith jones" (folded "smithjones", 10 >= 6), still detected.
        leaks = self._scan_single_escaped("Smith &amp; Jones Award", "committee-ent-3")
        self.assertEqual([lk.record_id for lk in leaks], ["committee-ent-3"])

    def test_both_forms_matching_same_location_report_once(self):
        # Both needle forms (raw + entity-resolved) of ONE withheld value
        # matching ONE location must yield ONE Leak, not two rows for the
        # same record/field/location. Real construction: the withheld
        # "Smith &amp; Jones Award" (entity text as data, R3-1a) meets the
        # raw form in an innocent-looking "Smith Amp Jones" span and the
        # resolved form in the single-escaped publication, in one text.
        import html as _html
        canary = "Smith &amp; Jones Award"
        types = {"implications": [{
            "id": "committee-mix-1", "categorie": "comite", "nom": "C",
            "role": "Membre", "organisation": "O", "debut": "2022-01",
            "fin": "2023-01", "description": canary,
            "private": {"description": True},
        }]}
        write_dataset(self.data, types)
        loaded = dataset.load_dataset(self.data, self.schema)
        hay = "<li>%s</li><p>Smith Amp Jones Award was there.</p>" % _html.escape(canary)
        leaks = dataset.scan_for_leaks({"page": hay}, loaded, dataset.scan_minimum())
        self.assertEqual([(lk.record_id, lk.location) for lk in leaks],
                         [("committee-mix-1", "page")])

class TestScanCollisionExemption(unittest.TestCase):
    # Plan 3 task 2 (spec D-U2 depth 2, now wired into the CLIs): withheld
    # ENUM VALUES that a published record of the SAME type carries at the
    # SAME field path (the shared "comite", "membre", the repeated dates
    # of a real dataset) cannot be attributed to the withheld record by a
    # text search - the page carries them legitimately either way, and
    # the projection (depth 1) is their confidentiality guarantee.
    # Refusing every such page made the wired scan a universal push-
    # blocker on realistic data (plan 2's fixtures proved it the moment
    # the scan ran in the CLIs). These values are reported EXEMPT, never
    # silent (R8); everything DISTINCTIVE keeps the scan's full teeth -
    # amounts, file numbers, names, free text. The exemption widens which
    # needles enter the search, never the depth-symmetric matching (plan
    # 1, settled design).

    SHARED = "comite"          # >= scan minimum (6): a real searchable needle
    DISTINCT = "Registre Reserve Omega"

    def _datasets(self, published_nom):
        return {
            "implications": [
                {"id": "imp-pub", "categorie": self.SHARED, "nom": published_nom,
                 "role": "Membre", "organisation": "Org Publique",
                 "debut": "2024-01", "fin": "2025-06"},
                {"id": "imp-hidden", "categorie": self.SHARED, "nom": self.DISTINCT,
                 "role": "Membre", "organisation": "Org Publique",
                 "debut": "2024-01", "fin": "2025-06", "publish": False},
            ],
        }

    def test_shared_enum_value_exempts_not_refuses(self):
        ds = self._datasets("Comite Visible")
        text = "<ul><li><strong>Comite Visible</strong> - Membre, Org Publique</li></ul>"
        result = dataset.scan({"page": text}, ds, dataset.scan_minimum())
        self.assertEqual(result.leaks, [], [l.describe() for l in result.leaks])
        self.assertIn("imp-hidden:categorie", [e.describe() for e in result.exempt])

    def test_distinctive_value_still_refused_same_layer(self):
        # teeth kept: the same withheld RECORD, but its distinctive NOM is
        # planted in the page - collision exemption must not soften that.
        ds = self._datasets("Comite Visible")
        text = "<p>" + self.DISTINCT + "</p>"
        result = dataset.scan({"page": text}, ds, dataset.scan_minimum())
        self.assertEqual([l.describe() for l in result.leaks],
                         ["imp-hidden:nom in page"])

    def test_same_path_carrier_exemption(self):
        # a private-marked field whose value a published record carries at
        # the same (type, path): exempt from the search, reported.
        ds = {
            "implications": [
                {"id": "imp-pub", "categorie": "comite", "nom": "Comite Visible",
                 "role": "Membre", "organisation": "Org Publique",
                 "debut": "2024-01", "fin": "2025-06"},
                {"id": "imp-priv", "categorie": "comite", "nom": "Comite Secret",
                 "role": "Membre", "organisation": "Org Publique",
                 "debut": "2024-01", "fin": "2025-06",
                 "private": {"organisation": True}},
            ],
        }
        text = "<div>Org Publique</div>"
        result = dataset.scan({"page": text}, ds, dataset.scan_minimum())
        self.assertEqual(result.leaks, [])
        self.assertIn("imp-priv:organisation", [e.describe() for e in result.exempt])

    def test_other_carrier_still_hunted(self):
        # the exemption is keyed on (type, field path, value): the same
        # string withheld under services.sujet, where no published record
        # carries it, is still a leak.
        ds2 = {"services": [
            {"id": "svc-pub", "type": "media", "sujet": "Sujet Visible",
             "diffuseur": "Emission Autre", "chaine": "C", "date": "2024-03"},
            {"id": "svc-hidden", "type": "media", "sujet": "Org Publique",
             "diffuseur": "Emission", "chaine": "C", "date": "2024-03",
             "publish": False},
        ]}
        result2 = dataset.scan({"page": "<div>Org Publique</div>"}, ds2, dataset.scan_minimum())
        self.assertEqual([l.describe() for l in result2.leaks],
                         ["svc-hidden:sujet in page"])

    def test_nested_index_drift_exempts(self):
        # sources[0] vs sources[1]: the path match strips indices, so a
        # repeated funder name across two grants is exempt (the fold is
        # legitimately on the page); the DISTINCTIVE withheld titre is
        # still hunted.
        ds = {
            "financement": [
                {"id": "g-pub", "titre": "Sub A", "debut": "2024-01", "fin": "2027-12",
                 "role": "CR", "statut": "Octroyee",
                 "sources": [{"organisme": "FRQNT Regulier", "programme": "P",
                              "montant_total": "1", "portion_recue": "1",
                              "competitif": "Oui"}],
                 "cochercheurs": []},
                {"id": "g-pri", "titre": "Sub Marin Pecaire", "debut": "2024-01",
                 "fin": "2027-12", "role": "CR", "statut": "Octroyee",
                 "sources": [{"organisme": "FRQNT Regulier", "programme": "P",
                              "montant_total": "2", "portion_recue": "2",
                              "competitif": "Oui"}],
                 "cochercheurs": [],
                 "private": {"sources": {"organisme": True}, "titre": True}},
            ],
        }
        result = dataset.scan({"page": "<p>FRQNT Regulier</p>"}, ds, dataset.scan_minimum())
        self.assertEqual(result.leaks, [])
        # the described path keeps the record's own shape (indexed)
        self.assertIn("g-pri:sources[0].organisme", [e.describe() for e in result.exempt])
        result2 = dataset.scan({"page": "<p>Sub Marin Pecaire</p>"}, ds, dataset.scan_minimum())
        self.assertEqual([l.describe() for l in result2.leaks],
                         ["g-pri:titre in page"])

    def test_canary_still_refused_after_exemption(self):
        # the plan-1 canary (distinctive) leaks through NOTHING: the
        # exemption must not have cost the scan its headline property.
        types = copy.deepcopy(one_of_each_type())
        leaks = dataset.scan_for_leaks({"p": "<p>" + CANARY + "</p>"},
                                       dataset.load_dataset(self._data(types)),
                                       dataset.scan_minimum())
        # the dotted path with index is the record's own shape (plan 1)
        self.assertEqual([l.describe() for l in leaks],
                         ["grant-abc-2024:sources[0].organisme in p"])

    def _data(self, types):
        import _fixtures
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = _fixtures.make_data_dir(tmp.name, {})
        write_dataset(data, types)
        return data


if __name__ == "__main__":
    unittest.main()
