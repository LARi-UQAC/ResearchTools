# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-19

"""Tests For The Hypothesis Register Validator And The Hand-Off Check.

Offline: every fixture is built in memory or in a temporary directory, no
network, no model, no machine-local configuration (R21). Every rule of the
validator has at least one failing fixture (R20). All identities are
fictitious (R34).
"""

import contextlib
import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import validate_register as vr  # noqa: E402

CONFIG = vr.load_config()


def build_handoff():
    """Build A Valid Hand-Off: Two Ranked Rows, One Unrated, One Unjudgeable."""
    def row(fw_id, status, layer, **extra):
        data = {
            "fw_id": fw_id, "citekey": "smith2021", "statement": "Statement of " + fw_id,
            "category": "method", "status": status, "covering_citekey": "",
            "reason": "reason", "effort": 2, "impact": 4, "recurrence": 1,
            "front_layer": layer, "pareto_score": 2.0, "confidence": "normal",
            "confidence_reasons": [], "partial_candidates": [], "unchecked_citekeys": [],
        }
        data.update(extra)
        return data

    return {
        "schema_version": 1,
        "basename": "rev",
        "counts": {"uncovered": 1, "partially_covered": 1, "remaining": 2,
                   "ranked_groups": 2, "unrated": 1, "unjudgeable": 1},
        "ranked": [
            row("FW1", "uncovered", 1),
            row("FW2", "partially-covered", 2, covering_citekey="smith2024",
                confidence="low", confidence_reasons=["unchecked_papers"]),
        ],
        "unrated": [row("FW3", "uncovered", 0, effort=0, impact=0)],
        "unjudgeable": [row("FW4", "unjudgeable", 0)],
    }


def provenance(fw_id="FW1", **extra):
    """Build The Provenance Block Copied From The Ranked Row Of The Fixture."""
    ranked = {row["fw_id"]: row for row in build_handoff()["ranked"]}
    row = ranked.get(fw_id, build_handoff()["ranked"][0])
    block = {
        "future_work_row": "rev:" + fw_id, "handoff": "rev_uncovered_futurework.json",
        "schema_version": 1, "status": row["status"], "front_layer": row["front_layer"],
        "confidence": row["confidence"], "confidence_reasons": list(row["confidence_reasons"]),
        "covering_citekey": row["covering_citekey"], "covering_quote": "",
        "gap": "G1", "pareto_cell": None, "plan_goal": None,
    }
    block.update(extra)
    return block


def base_record(rid, kind, **extra):
    """Build One Record With Every Required Field And Neutral Defaults."""
    record = {
        "id": rid, "kind": kind, "statement": "Statement " + rid, "residual": None,
        "derives_from": None, "origin": "human", "formation_stage": "independent",
        "lifecycle": "draft", "provenance": None, "evidence_status": "search-incomplete",
        "predictions": [], "rivals": [], "null_information": None, "test": None,
        "tolerance": None, "statistics": None, "manipulation_check": None,
        "owner": None, "revisit_trigger": None, "outcome": "untested",
        "outcome_cause": None, "perimeter": None, "flags": [],
    }
    record.update(extra)
    return record


def build_register():
    """Build A Valid Register: Scientific, Statistical, Simplification, Working."""
    scientific = base_record(
        "H1", "scientific", provenance=provenance("FW1"),
        predictions=[{"text": "amplitude grows", "expected_if_focal": "super-linear growth",
                      "expected_if_rival": "linear growth", "falsifier": "linear within five percent",
                      "boundary_conditions": "payload range of the rig", "prospective": True}],
        rivals=["Coulomb friction explains it"],
        null_information="a null result keeps the Coulomb model in the controller design",
        test="vibration amplitude measured per payload step")
    statistical = base_record(
        "H2", "statistical", derives_from="H1",
        statistics={"h0": "slope equals one", "h1": "slope above one", "test_name": "slope test",
                    "alpha": 0.05, "effect_size": 0.3, "effect_size_provenance": "sesoi",
                    "power_or_mde": "power 0.8 at 20 specimens", "unit": "specimen",
                    "nuisance_factors": ["batch"]})
    simplification = base_record(
        "H3", "simplification", derives_from="H1",
        tolerance={"bound": 0.5, "unit": "mm", "domain_value": "positioning accuracy specification",
                   "check": "modal analysis", "check_status": "pending"})
    working = base_record(
        "H4", "working", provenance={"future_work_row": None, "gap": None, "pareto_cell": None,
                                     "plan_goal": "O1"},
        test="milestone M2 reached by week six", owner="principal investigator",
        revisit_trigger="M2 slips by two weeks")
    return {"schema_version": 1, "basename": "rev", "work": "fixture work",
            "profile": "engineering", "language": "en",
            "sources": {"handoff": "rev_uncovered_futurework.json"},
            "hypotheses": [scientific, statistical, simplification, working]}


def codes(violations):
    """Return The Set Of Violation Codes."""
    return {violation["code"] for violation in violations}


def find(register, rid):
    """Return The Record With The Given Id."""
    return next(r for r in register["hypotheses"] if r["id"] == rid)


class ConfigTests(unittest.TestCase):
    """The Config Loader Names A Missing Key And The File (R3)."""

    def test_loads_values(self):
        self.assertIn("scientific", CONFIG["kinds"])

    def test_a_config_entry_that_is_not_an_object_names_key_and_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = json.loads((Path(vr.__file__).resolve().parent / "register_config.json").read_text(encoding="utf-8"))
            raw["kinds"] = 5
            path = Path(tmp) / "register_config.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                vr.load_config(str(path))
            self.assertIn("kinds", str(caught.exception))

    def test_main_reports_a_broken_config_as_an_unreadable_input(self):
        original = vr.load_config
        vr.load_config = lambda *a, **k: (_ for _ in ()).throw(ValueError("broken config"))
        try:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = vr.main(["check", "unused.json"])
        finally:
            vr.load_config = original
        self.assertEqual(code, 1)

    def test_missing_key_names_key_and_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "register_config.json"
            path.write_text(json.dumps({"kinds": {"value": ["x"]}}), encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                vr.load_config(str(path))
            self.assertIn("max_input_bytes", str(caught.exception))
            self.assertIn("register_config.json", str(caught.exception))


class SafeLoadTests(unittest.TestCase):
    """The Loader Refuses Unsafe Input (K-Dense Safety Model, R24)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_reads_valid_file(self):
        path = self.write("a.json", '{"a": 1}')
        self.assertEqual(vr.load_json_safe(path, 1000), {"a": 1})

    def test_refuses_url_like_path(self):
        with self.assertRaises(vr.InputRefused):
            vr.load_json_safe("https://example.org/x.json", 1000)

    def test_refuses_missing_file(self):
        with self.assertRaises(vr.InputRefused):
            vr.load_json_safe(str(self.dir / "absent.json"), 1000)

    def test_refuses_directory(self):
        with self.assertRaises(vr.InputRefused):
            vr.load_json_safe(str(self.dir), 1000)

    def test_refuses_oversize(self):
        path = self.write("big.json", '{"a": "' + "x" * 200 + '"}')
        with self.assertRaises(vr.InputRefused):
            vr.load_json_safe(path, 50)

    def test_refuses_duplicate_keys(self):
        path = self.write("dup.json", '{"a": 1, "a": 2}')
        with self.assertRaises(vr.InputRefused):
            vr.load_json_safe(path, 1000)

    def test_refuses_nan(self):
        path = self.write("nan.json", '{"a": NaN}')
        with self.assertRaises(vr.InputRefused):
            vr.load_json_safe(path, 1000)

    def test_refuses_invalid_json(self):
        path = self.write("bad.json", "{not json")
        with self.assertRaises(vr.InputRefused):
            vr.load_json_safe(path, 1000)

    def test_refuses_symlink(self):
        target = self.write("t.json", "{}")
        link = self.dir / "link.json"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation not permitted on this machine")
        with self.assertRaises(vr.InputRefused):
            vr.load_json_safe(str(link), 1000)


    def test_accepts_a_file_below_a_linked_ancestor(self):
        if os.name != "nt":
            self.skipTest("junctions exist on Windows only")
        real = self.dir / "real"
        real.mkdir()
        (real / "a.json").write_text('{"a": 1}', encoding="utf-8")
        junction = self.dir / "junction"
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(junction), str(real)],
                              capture_output=True, timeout=30)
        if made.returncode != 0:
            self.skipTest("junction creation not permitted")
        self.assertEqual(vr.load_json_safe(str(junction / "a.json"), 1000), {"a": 1})


class CheckRegisterTests(unittest.TestCase):
    """One Failing Fixture Per Mechanical Rule Of The Protocol."""

    def setUp(self):
        self.register = build_register()

    def violations(self):
        return vr.check_register(self.register, CONFIG)

    def test_valid_register_is_clean(self):
        self.assertEqual(self.violations(), [])

    def test_unknown_register_schema_stops(self):
        self.register["schema_version"] = 2
        self.assertIn("UNKNOWN_REGISTER_SCHEMA", codes(self.violations()))

    def test_missing_required_field(self):
        del find(self.register, "H1")["origin"]
        self.assertIn("MISSING_FIELD", codes(self.violations()))

    def test_hg1_bad_kind(self):
        find(self.register, "H1")["kind"] = "hunch"
        self.assertIn("BAD_ENUM", codes(self.violations()))

    def test_a_null_id_is_malformed_and_cannot_hide_a_missing_child(self):
        find(self.register, "H1")["id"] = None
        found = codes(self.violations())
        self.assertIn("MALFORMED_RECORD", found)

    def test_a_blank_id_is_malformed(self):
        find(self.register, "H4")["id"] = "  "
        self.assertIn("MALFORMED_RECORD", codes(self.violations()))

    def test_duplicate_id(self):
        find(self.register, "H2")["id"] = "H1"
        self.assertIn("DUPLICATE_ID", codes(self.violations()))

    def test_hg2_forbidden_lifecycle(self):
        find(self.register, "H1")["lifecycle"] = "proven"
        self.assertIn("FORBIDDEN_LIFECYCLE", codes(self.violations()))

    def test_hg3_orphan_scientific(self):
        find(self.register, "H1")["provenance"] = {"future_work_row": None, "gap": None,
                                                    "pareto_cell": None, "plan_goal": None}
        self.assertIn("ORPHAN", codes(self.violations()))

    def test_hs1_scientific_does_not_inherit(self):
        find(self.register, "H1")["provenance"] = None
        self.assertIn("ORPHAN", codes(self.violations()))

    def test_hg3_child_inherits_parent_provenance(self):
        self.assertNotIn("ORPHAN", codes(self.violations()))

    def test_hg4_score_field_refused(self):
        find(self.register, "H1")["score"] = 0.9
        self.assertIn("FORBIDDEN_FIELD", codes(self.violations()))

    def test_hg9_bad_origin(self):
        find(self.register, "H1")["origin"] = "oracle"
        self.assertIn("BAD_ENUM", codes(self.violations()))

    def test_hg11_bad_evidence_status(self):
        find(self.register, "H1")["evidence_status"] = "proven-novel"
        self.assertIn("BAD_ENUM", codes(self.violations()))

    def test_hs2_missing_falsifier(self):
        find(self.register, "H1")["predictions"][0]["falsifier"] = ""
        self.assertIn("PREDICTION_INCOMPLETE", codes(self.violations()))

    def test_hs3_prospective_must_be_boolean(self):
        find(self.register, "H1")["predictions"][0]["prospective"] = "yes"
        self.assertIn("PREDICTION_INCOMPLETE", codes(self.violations()))

    def test_scientific_without_prediction(self):
        find(self.register, "H1")["predictions"] = []
        self.assertIn("PREDICTION_INCOMPLETE", codes(self.violations()))

    def test_hs4_identical_expectations(self):
        prediction = find(self.register, "H1")["predictions"][0]
        prediction["expected_if_rival"] = "  Super-linear   growth "
        self.assertIn("NONDISCRIMINATING_PREDICTION", codes(self.violations()))

    def test_hs4_focal_listed_as_rival(self):
        record = find(self.register, "H1")
        record["rivals"].append(record["statement"])
        self.assertIn("FOCAL_IS_RIVAL", codes(self.violations()))

    def test_hs7_no_statistical_child(self):
        self.register["hypotheses"].remove(find(self.register, "H2"))
        self.assertIn("NO_STATISTICAL_CHILD", codes(self.violations()))

    def test_hs8_infirmation_without_power(self):
        find(self.register, "H1")["outcome"] = "infirmation"
        find(self.register, "H1")["perimeter"] = "rig"
        find(self.register, "H1")["manipulation_check"] = {"proxy": "p", "floor": 5, "passed": True}
        find(self.register, "H2")["statistics"]["power_or_mde"] = ""
        self.assertIn("INFIRMATION_UNGATED", codes(self.violations()))

    def test_hs10_infirmation_with_failed_manipulation_check(self):
        find(self.register, "H1")["outcome"] = "infirmation"
        find(self.register, "H1")["perimeter"] = "rig"
        find(self.register, "H1")["manipulation_check"] = {"proxy": "p", "floor": 5, "passed": False}
        self.assertIn("INFIRMATION_UNGATED", codes(self.violations()))

    def test_infirmation_gated_passes_when_both_hold(self):
        find(self.register, "H1")["outcome"] = "infirmation"
        find(self.register, "H1")["perimeter"] = "rig"
        find(self.register, "H1")["manipulation_check"] = {"proxy": "p", "floor": 5, "passed": True}
        self.assertNotIn("INFIRMATION_UNGATED", codes(self.violations()))

    def test_indeterminate_needs_a_cause(self):
        find(self.register, "H1")["outcome"] = "indeterminate"
        find(self.register, "H1")["perimeter"] = "rig"
        self.assertIn("OUTCOME_CAUSE_MISSING", codes(self.violations()))

    def test_renamed_outcome_role_keeps_the_infirmation_gate(self):
        config = dict(CONFIG, outcomes=["confirmed", "infirmed", "indeterminate", "untested"],
                      outcome_infirmation="infirmed")
        find(self.register, "H1")["outcome"] = "infirmed"
        find(self.register, "H1")["perimeter"] = "rig"
        found = codes(vr.check_register(self.register, config))
        self.assertIn("INFIRMATION_UNGATED", found)

    def test_statistical_skeleton_is_clean_at_draft(self):
        find(self.register, "H2")["statistics"] = {"h0": "slope equals one", "h1": "slope above one",
                                                    "test_name": "slope test"}
        self.assertNotIn("STATISTICS_INCOMPLETE", codes(self.violations()))

    def test_statistical_skeleton_fails_once_test_ready(self):
        find(self.register, "H2")["statistics"] = {"h0": "slope equals one", "h1": "slope above one",
                                                    "test_name": "slope test"}
        find(self.register, "H2")["lifecycle"] = "test-ready"
        self.assertIn("STATISTICS_INCOMPLETE", codes(self.violations()))

    def test_skeleton_without_h0_fails_even_at_draft(self):
        find(self.register, "H2")["statistics"] = {"h1": "slope above one", "test_name": "slope test"}
        self.assertIn("STATISTICS_INCOMPLETE", codes(self.violations()))

    def test_derives_from_of_the_wrong_type_is_a_violation_not_a_crash(self):
        find(self.register, "H2")["derives_from"] = ["H1"]
        self.assertIn("MALFORMED_RECORD", codes(self.violations()))

    def test_rivals_of_the_wrong_type_is_a_violation_not_a_crash(self):
        find(self.register, "H1")["rivals"] = 5
        self.assertIn("MALFORMED_RECORD", codes(self.violations()))

    def test_id_of_the_wrong_type_is_a_violation_not_a_crash(self):
        find(self.register, "H2")["id"] = ["H2"]
        self.assertIn("MALFORMED_RECORD", codes(self.violations()))

    def test_hs9_tested_needs_perimeter(self):
        find(self.register, "H1")["lifecycle"] = "tested"
        self.assertIn("PERIMETER_MISSING", codes(self.violations()))

    def test_hs11_null_information_required(self):
        find(self.register, "H1")["null_information"] = ""
        self.assertIn("NULL_INFORMATION_MISSING", codes(self.violations()))

    def test_hm1_tolerance_must_be_numeric(self):
        find(self.register, "H3")["tolerance"]["bound"] = "negligible"
        self.assertIn("TOLERANCE_INVALID", codes(self.violations()))

    def test_hm1_boolean_is_not_a_bound(self):
        find(self.register, "H3")["tolerance"]["bound"] = True
        self.assertIn("TOLERANCE_INVALID", codes(self.violations()))

    def test_hm1_missing_domain_value(self):
        find(self.register, "H3")["tolerance"]["domain_value"] = ""
        self.assertIn("TOLERANCE_INVALID", codes(self.violations()))

    def test_hm1_missing_tolerance(self):
        find(self.register, "H3")["tolerance"] = None
        self.assertIn("TOLERANCE_INVALID", codes(self.violations()))

    def test_hm3_simplification_must_derive_from_scientific(self):
        find(self.register, "H3")["derives_from"] = "H2"
        self.assertIn("BAD_PARENT_KIND", codes(self.violations()))

    def test_ht1_statistical_needs_parent(self):
        find(self.register, "H2")["derives_from"] = None
        self.assertIn("BAD_PARENT_KIND", codes(self.violations()))

    def test_unknown_parent(self):
        find(self.register, "H2")["derives_from"] = "H99"
        self.assertIn("UNKNOWN_PARENT", codes(self.violations()))

    def test_hm6_bad_profile(self):
        self.register["profile"] = "astrology"
        self.assertIn("BAD_ENUM", codes(self.violations()))

    def test_hw1_working_needs_plan_goal(self):
        find(self.register, "H4")["provenance"]["plan_goal"] = None
        self.assertIn("WORKING_INCOMPLETE", codes(self.violations()))

    def test_hw4_working_needs_owner_and_trigger(self):
        find(self.register, "H4")["owner"] = ""
        self.assertIn("WORKING_INCOMPLETE", codes(self.violations()))

    def test_ht2_alpha_must_be_stated(self):
        find(self.register, "H2")["lifecycle"] = "test-ready"
        find(self.register, "H2")["statistics"]["alpha"] = None
        self.assertIn("STATISTICS_INCOMPLETE", codes(self.violations()))

    def test_ht2_alpha_out_of_range(self):
        find(self.register, "H2")["lifecycle"] = "test-ready"
        find(self.register, "H2")["statistics"]["alpha"] = 1.5
        self.assertIn("STATISTICS_INCOMPLETE", codes(self.violations()))

    def test_ht5_tested_statistical_needs_unit(self):
        find(self.register, "H2")["lifecycle"] = "tested"
        find(self.register, "H2")["perimeter"] = "rig"
        find(self.register, "H2")["statistics"]["unit"] = ""
        self.assertIn("STATISTICS_INCOMPLETE", codes(self.violations()))

    def test_ht7_bad_effect_size_provenance(self):
        find(self.register, "H2")["statistics"]["effect_size_provenance"] = "gut feeling"
        self.assertIn("BAD_ENUM", codes(self.violations()))

    def test_flag_needs_prefix(self):
        find(self.register, "H1")["flags"] = ["ORPHAN"]
        self.assertIn("BAD_FLAG", codes(self.violations()))

    def test_violation_carries_record_and_rule(self):
        find(self.register, "H1")["origin"] = "oracle"
        violation = self.violations()[0]
        self.assertEqual(violation["record"], "H1")
        self.assertTrue(violation["rule"])


class CheckHandoffTests(unittest.TestCase):
    """The Binding To The contributions-map Hand-Off, Rules HC1 To HC8."""

    def setUp(self):
        self.register = build_register()
        self.handoff = build_handoff()
        self.contributions = None

    def violations(self):
        return vr.check_handoff(self.register, self.handoff, CONFIG,
                                handoff_name="rev_uncovered_futurework.json",
                                contributions=self.contributions)

    def test_valid_binding_is_clean(self):
        self.assertEqual(self.violations(), [])

    def test_hc7_unknown_schema_stops(self):
        self.handoff["schema_version"] = 2
        self.assertEqual(codes(self.violations()), {"UNKNOWN_HANDOFF_SCHEMA"})

    def test_hc7_counts_must_reconcile(self):
        self.handoff["counts"]["remaining"] = 5
        self.assertIn("COUNTS_MISMATCH", codes(self.violations()))

    def test_hc7_ranked_groups_must_match_rows(self):
        self.handoff["counts"]["ranked_groups"] = 9
        self.assertIn("COUNTS_MISMATCH", codes(self.violations()))

    def test_hc1_unknown_fw_id(self):
        find(self.register, "H1")["provenance"]["future_work_row"] = "rev:FW99"
        self.assertIn("UNKNOWN_FW_ID", codes(self.violations()))

    def test_hc1_scientific_with_no_anchor_at_all_needs_a_binding(self):
        provenance_block = find(self.register, "H1")["provenance"]
        provenance_block["future_work_row"] = None
        provenance_block["gap"] = None
        self.assertIn("MISSING_FW_BINDING", codes(self.violations()))

    def test_hc1_scientific_raised_on_a_gap_alone_is_allowed(self):
        find(self.register, "H1")["provenance"]["future_work_row"] = None
        self.assertNotIn("MISSING_FW_BINDING", codes(self.violations()))

    def test_hand_off_fw_id_of_the_wrong_type_is_ignored_not_a_crash(self):
        self.handoff["ranked"][0]["fw_id"] = ["FW1"]
        self.assertIn("UNKNOWN_FW_ID", codes(self.violations()))

    def test_hc3_quote_that_is_a_small_fragment_is_refused(self):
        record = find(self.register, "H1")
        record["provenance"] = provenance("FW2", covering_quote="covering")
        record["residual"] = "the part left open"
        self.contributions = [{"citekey": "smith2024", "status": "ok",
                               "sentences": [{"text": "A long verbatim covering sentence of the paper."}]}]
        self.assertIn("QUOTE_NOT_FOUND", codes(self.violations()))

    def test_hc3_extractor_sentence_key_is_read(self):
        record = find(self.register, "H1")
        record["provenance"] = provenance("FW2", covering_quote="Verbatim covering sentence.")
        record["residual"] = "the part left open"
        self.contributions = [{"citekey": "smith2024", "status": "ok",
                               "sentences": [{"sentence": "Verbatim covering sentence."}]}]
        self.assertEqual(self.violations(), [])

    def test_hc1_basename_must_match(self):
        find(self.register, "H1")["provenance"]["future_work_row"] = "other:FW1"
        self.assertIn("BASENAME_MISMATCH", codes(self.violations()))

    def test_a_ranked_row_that_is_not_open_supports_nothing(self):
        self.handoff["ranked"][0]["status"] = "unjudgeable"
        self.assertIn("UNSUPPORTED_ROW", codes(self.violations()))

    def test_a_repeated_fw_id_in_the_ranked_list_is_a_malformed_hand_off(self):
        self.handoff["ranked"][1]["fw_id"] = "FW1"
        self.assertIn("MALFORMED_HANDOFF", codes(self.violations()))

    def test_hc5_unrated_row_supports_nothing(self):
        find(self.register, "H1")["provenance"]["future_work_row"] = "rev:FW3"
        self.assertIn("UNSUPPORTED_ROW", codes(self.violations()))

    def test_hc5_unjudgeable_row_supports_nothing(self):
        find(self.register, "H1")["provenance"]["future_work_row"] = "rev:FW4"
        self.assertIn("UNSUPPORTED_ROW", codes(self.violations()))

    def test_hc2_front_layer_must_be_copied(self):
        find(self.register, "H1")["provenance"]["front_layer"] = 3
        self.assertIn("COPY_MISMATCH", codes(self.violations()))

    def test_hc4_confidence_must_be_copied(self):
        second = self.register["hypotheses"][0]
        second["provenance"] = provenance("FW2", covering_quote="Verbatim covering sentence.")
        second["residual"] = "the residual only"
        second["provenance"]["confidence"] = "normal"
        self.assertIn("COPY_MISMATCH", codes(self.violations()))

    def test_status_must_be_copied(self):
        find(self.register, "H1")["provenance"]["status"] = "partially-covered"
        self.assertIn("COPY_MISMATCH", codes(self.violations()))

    def test_schema_version_must_be_copied(self):
        find(self.register, "H1")["provenance"]["schema_version"] = 7
        self.assertIn("COPY_MISMATCH", codes(self.violations()))

    def test_handoff_name_must_match(self):
        find(self.register, "H1")["provenance"]["handoff"] = "another_file.json"
        self.assertIn("HANDOFF_NAME_MISMATCH", codes(self.violations()))

    def test_hc8_two_scientific_records_on_one_row(self):
        clone = copy.deepcopy(find(self.register, "H1"))
        clone["id"] = "H5"
        self.register["hypotheses"].append(clone)
        self.assertIn("DUPLICATE_BINDING", codes(self.violations()))

    def test_hc3_partial_row_needs_residual_and_quote(self):
        find(self.register, "H1")["provenance"] = provenance("FW2")
        self.assertIn("RESIDUAL_MISSING", codes(self.violations()))

    def test_hc3_partial_row_with_residual_and_quote_is_clean(self):
        record = find(self.register, "H1")
        record["provenance"] = provenance("FW2", covering_quote="Verbatim covering sentence.")
        record["residual"] = "the part left open"
        self.assertEqual(self.violations(), [])

    def test_hc3_quote_must_exist_in_contributions(self):
        record = find(self.register, "H1")
        record["provenance"] = provenance("FW2", covering_quote="An invented sentence.")
        record["residual"] = "the part left open"
        self.contributions = [{"citekey": "smith2024", "status": "ok",
                               "sentences": [{"text": "Verbatim   covering sentence."}]}]
        self.assertIn("QUOTE_NOT_FOUND", codes(self.violations()))

    def test_hc3_quote_found_modulo_whitespace(self):
        record = find(self.register, "H1")
        record["provenance"] = provenance("FW2", covering_quote="Verbatim covering sentence.")
        record["residual"] = "the part left open"
        self.contributions = [{"citekey": "smith2024", "status": "ok",
                               "sentences": [{"text": "Verbatim   covering\nsentence."}]}]
        self.assertEqual(self.violations(), [])


    def test_contributions_object_form_is_accepted(self):
        record = find(self.register, "H1")
        record["provenance"] = provenance("FW2", covering_quote="Verbatim covering sentence.")
        record["residual"] = "the part left open"
        self.contributions = {"papers": [{"citekey": "smith2024", "status": "ok",
                                          "sentences": [{"text": "Verbatim covering sentence."}]}]}
        self.assertEqual(self.violations(), [])

    def test_contributions_with_unusable_structure_is_refused(self):
        record = find(self.register, "H1")
        record["provenance"] = provenance("FW2", covering_quote="Verbatim covering sentence.")
        record["residual"] = "the part left open"
        self.contributions = {"unexpected": 1}
        with self.assertRaises(vr.InputRefused):
            self.violations()


WRONG_VALUES = [None, True, 0, -1, 10 ** 400, 1.5, "", "x", [], [1], ["H1"], {}, {"a": 1}, [[]], [{}]]


def field_paths(node, prefix=()):
    """Yield the path of every value, containers included, in a nested structure."""
    yield prefix
    if isinstance(node, dict):
        for key, value in node.items():
            yield from field_paths(value, prefix + (key,))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from field_paths(value, prefix + (index,))


def with_value(root, path, value):
    """Return a deep copy of root with the value at path replaced."""
    clone = copy.deepcopy(root)
    if not path:
        return value
    holder = clone
    for step in path[:-1]:
        holder = holder[step]
    holder[path[-1]] = value
    return clone


class RobustnessTests(unittest.TestCase):
    """No Input, However Malformed, Makes The Validator Raise: It Reports Or Refuses (R12, R17)."""

    def test_check_register_never_raises_on_a_wrongly_typed_field(self):
        base = build_register()
        for path in field_paths(base):
            for value in WRONG_VALUES:
                mutated = with_value(base, path, value)
                try:
                    result = vr.check_register(mutated, CONFIG)
                except Exception as error:  # noqa: BLE001 - the point of the test
                    self.fail("check_register raised %s at %s = %r" % (type(error).__name__, path, value))
                self.assertIsInstance(result, list)

    def test_check_handoff_never_raises_on_a_wrongly_typed_field(self):
        register = build_register()
        base = build_handoff()
        for path in field_paths(base):
            for value in WRONG_VALUES:
                mutated = with_value(base, path, value)
                try:
                    vr.check_handoff(register, mutated, CONFIG, "rev_uncovered_futurework.json", None)
                except Exception as error:  # noqa: BLE001
                    self.fail("check_handoff raised %s on hand-off at %s = %r" % (type(error).__name__, path, value))

    def test_check_handoff_never_raises_on_a_wrongly_typed_register_field(self):
        handoff = build_handoff()
        base = build_register()
        record = find(base, "H1")
        record["provenance"] = provenance("FW2", covering_quote="Verbatim covering sentence.")
        record["residual"] = "the part left open"
        contributions = [{"citekey": "smith2024", "status": "ok", "sentences": [{"text": "Verbatim covering sentence."}]}]
        for path in field_paths(base):
            for value in WRONG_VALUES:
                mutated = with_value(base, path, value)
                try:
                    vr.check_handoff(mutated, handoff, CONFIG, "rev_uncovered_futurework.json", contributions)
                except vr.InputRefused:
                    pass
                except Exception as error:  # noqa: BLE001
                    self.fail("check_handoff raised %s on register at %s = %r" % (type(error).__name__, path, value))

    def test_contributions_of_any_shape_never_raise_anything_but_a_refusal(self):
        register = build_register()
        record = find(register, "H1")
        record["provenance"] = provenance("FW2", covering_quote="Verbatim covering sentence.")
        record["residual"] = "the part left open"
        shapes = [None, 5, "x", [], {}, [None], [5], [{"citekey": ["smith2024"]}], [{"citekey": "smith2024", "sentences": 5}],
                  [{"citekey": "smith2024", "sentences": [5, None, {"text": 7}, {"sentence": ["a"]}]}],
                  {"papers": 5}, {"papers": [None]}]
        for shape in shapes:
            try:
                vr.check_handoff(register, build_handoff(), CONFIG, "rev_uncovered_futurework.json", shape)
            except vr.InputRefused:
                pass
            except Exception as error:  # noqa: BLE001
                self.fail("check_handoff raised %s on contributions %r" % (type(error).__name__, shape))

    def test_a_register_that_is_not_an_object_is_reported(self):
        for value in (None, 5, "x", [], [1]):
            self.assertIn("UNKNOWN_REGISTER_SCHEMA", codes(vr.check_register(value, CONFIG)))

    def test_deeply_nested_json_is_refused_not_a_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deep.json"
            path.write_text("[" * 200000 + "]" * 200000, encoding="utf-8")
            with self.assertRaises(vr.InputRefused):
                vr.load_json_safe(str(path), 10 ** 7)

    def test_main_never_raises_on_a_hostile_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            for index, text in enumerate(["null", "5", '"x"', "[]", "[[[[]]]]", '{"schema_version": 1, "hypotheses": 5}',
                                          '{"schema_version": 1, "hypotheses": [5, null, [], {}]}']):
                path = Path(tmp) / ("h%d.json" % index)
                path.write_text(text, encoding="utf-8")
                for command in (["check", str(path)], ["check-handoff", str(path), str(path)]):
                    out, err = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        code = vr.main(command)
                    self.assertIn(code, (0, 1, 2), (command, text))


class MainTests(unittest.TestCase):
    """The Command Line: Exit Codes, JSON On Stdout, Report Writing (R12, R16, R17)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def dump(self, name, data):
        path = self.dir / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return str(path)

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = vr.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_check_clean_exits_zero(self):
        path = self.dump("reg.json", build_register())
        code, out, _ = self.run_main(["check", path])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["ok"])

    def test_check_violation_exits_two_with_json(self):
        register = build_register()
        find(register, "H1")["origin"] = "oracle"
        code, out, _ = self.run_main(["check", self.dump("reg.json", register)])
        self.assertEqual(code, 2)
        self.assertIn("BAD_ENUM", {v["code"] for v in json.loads(out)["violations"]})

    def test_unreadable_input_exits_one(self):
        code, _, err = self.run_main(["check", str(self.dir / "absent.json")])
        self.assertEqual(code, 1)
        self.assertTrue(err)

    def test_check_handoff_clean_exits_zero(self):
        reg = self.dump("rev_hypotheses.register.json", build_register())
        hand = self.dump("rev_uncovered_futurework.json", build_handoff())
        code, out, _ = self.run_main(["check-handoff", reg, hand])
        self.assertEqual(code, 0, out)

    def test_check_handoff_violation_exits_two(self):
        register = build_register()
        find(register, "H1")["provenance"]["front_layer"] = 3
        reg = self.dump("rev_hypotheses.register.json", register)
        hand = self.dump("rev_uncovered_futurework.json", build_handoff())
        code, out, _ = self.run_main(["check-handoff", reg, hand])
        self.assertEqual(code, 2)
        self.assertIn("COPY_MISMATCH", {v["code"] for v in json.loads(out)["violations"]})

    def test_check_handoff_with_contributions_file(self):
        register = build_register()
        record = find(register, "H1")
        record["provenance"] = provenance("FW2", covering_quote="Verbatim covering sentence.")
        record["residual"] = "open part"
        reg = self.dump("rev_hypotheses.register.json", register)
        hand = self.dump("rev_uncovered_futurework.json", build_handoff())
        contributions = self.dump("contributions.json", [
            {"citekey": "smith2024", "status": "ok", "sentences": [{"text": "Verbatim covering sentence."}]}])
        code, _, _ = self.run_main(["check-handoff", reg, hand, "--contributions", contributions])
        self.assertEqual(code, 0)

    def test_report_written_atomically(self):
        report = self.dir / "report.json"
        path = self.dump("reg.json", build_register())
        code, _, _ = self.run_main(["check", path, "--report", str(report)])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(report.read_text(encoding="utf-8"))["ok"])

    def test_report_refuses_overwrite_without_force(self):
        report = self.dir / "report.json"
        report.write_text("keep me", encoding="utf-8")
        path = self.dump("reg.json", build_register())
        code, _, err = self.run_main(["check", path, "--report", str(report)])
        self.assertEqual(code, 1)
        self.assertEqual(report.read_text(encoding="utf-8"), "keep me")
        self.assertTrue(err)

    def test_report_may_not_overwrite_an_input_even_with_force(self):
        path = self.dump("reg.json", build_register())
        before = Path(path).read_text(encoding="utf-8")
        code, _, err = self.run_main(["check", path, "--report", path, "--force"])
        self.assertEqual(code, 1)
        self.assertEqual(Path(path).read_text(encoding="utf-8"), before)
        self.assertIn("input", err)

    def test_report_may_not_overwrite_the_handoff_either(self):
        reg = self.dump("rev_hypotheses.register.json", build_register())
        hand = self.dump("rev_uncovered_futurework.json", build_handoff())
        before = Path(hand).read_text(encoding="utf-8")
        code, _, _ = self.run_main(["check-handoff", reg, hand, "--report", hand, "--force"])
        self.assertEqual(code, 1)
        self.assertEqual(Path(hand).read_text(encoding="utf-8"), before)

    def test_report_overwrite_with_force(self):
        report = self.dir / "report.json"
        report.write_text("old", encoding="utf-8")
        path = self.dump("reg.json", build_register())
        code, _, _ = self.run_main(["check", path, "--report", str(report), "--force"])
        self.assertEqual(code, 0)
        self.assertIn('"ok"', report.read_text(encoding="utf-8"))

    def test_dry_run_writes_nothing(self):
        report = self.dir / "report.json"
        path = self.dump("reg.json", build_register())
        code, _, err = self.run_main(["check", path, "--report", str(report), "--dry-run"])
        self.assertEqual(code, 0)
        self.assertFalse(report.exists())
        self.assertIn("dry-run", err)


if __name__ == "__main__":
    unittest.main()
