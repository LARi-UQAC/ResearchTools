# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
Offline tests of the project-plan scripts (no network, no LaTeX, fictitious data).

Run: python .claude/skills/project-plan/scripts/Test/test_project_plan.py
"""
from __future__ import annotations

import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import pp_compute  # noqa: E402
import pp_render  # noqa: E402
import project_plan  # noqa: E402
from pp_model import ProjectPlanError, validate  # noqa: E402
from pp_model import load as pp_model_load  # noqa: E402

LEVELS = [
    {"key": "faible", "label": "Low", "min": 1, "max": 4, "contingency": 0.05, "rgb": [0, 255, 0]},
    {"key": "moyen", "label": "Medium", "min": 5, "max": 9, "contingency": 0.10, "rgb": [255, 255, 0]},
    {"key": "eleve", "label": "High", "min": 10, "max": 16, "contingency": 0.20, "rgb": [255, 160, 0]},
    {"key": "critique", "label": "Critical", "min": 17, "max": 25, "contingency": 0.35, "rgb": [255, 0, 0]},
]


def fixture() -> dict:
    """A small fictitious project: two lots, three tasks, two risks, two sessions."""
    return {
        "meta": {"title": "Projet fictif", "client": "Client Exemple", "provider": "Labo Exemple",
                 "date": "2030-01-01", "hours_provenance": "fixture"},
        "calendar": {"start_monday": "2030-01-07", "weeks": 10,
                     "month_names": ["jan", "fev", "mar", "avr", "mai", "jun", "jul", "aou", "sep", "oct", "nov", "dec"],
                     "month_full_names": ["January", "February", "March", "April", "May", "June", "July",
                                          "August", "September", "October", "November", "December"],
                     "sessions": [{"name": "S1", "start_week": 1, "end_week": 5},
                                  {"name": "S2", "start_week": 6, "end_week": 10}]},
        "risk_model": {"provenance": "fixture", "likelihood_labels": ["1", "2", "3", "4", "5"],
                       "impact_labels": ["1", "2", "3", "4", "5"], "levels": copy.deepcopy(LEVELS),
                       "grades": [{"label": "A", "min_pct": 85}, {"label": "B", "min_pct": 65},
                                  {"label": "C", "min_pct": 0}]},
        "cost": {"currency": "$", "billing_increment_hours": 0.25,
                 "bank": {"label": "Bank", "hours": 135, "price": 15000, "max_per_session": 2, "provenance": "f"},
                 "blended": {"label": "Blended", "rate": 160, "people": 3, "hours_per_week_each": 10, "provenance": "f"}},
        "assessment": {"provenance": "f", "categories": [
            {"name": "A. Risk", "max": 2.5, "from_risks": True},
            {"name": "B. Feasibility", "max": 2.0, "before": 3, "after": 4, "why": "f"}]},
        "lots": [{"id": "L0", "name": "Lot zero", "rgb": [10, 20, 30]},
                 {"id": "L1", "name": "Lot one & co", "rgb": [40, 50, 60], "buffer_after": "T02"}],
        "tasks": [
            {"id": "T01", "lot": "L0", "name": "Task 50 % done", "hours": 100, "start": 1, "end": 4,
             "deliverable": "Deliverable_1", "risks": ["R01", "R02"]},
            {"id": "T02", "lot": "L1", "name": "Task two", "hours": 40, "start": 5, "end": 7,
             "deliverable": "Deliverable 2", "risks": ["R02"], "local_code": True},
            {"id": "T03", "lot": "L1", "name": "Task without risk", "hours": 20, "start": 8, "end": 9,
             "deliverable": "Deliverable 3", "risks": []},
        ],
        "risks": [
            {"id": "R01", "name": "Critical risk", "cause": "c", "before": {"L": 5, "I": 4},
             "after": {"L": 2, "I": 2}, "host": "T01", "mitigation_hours": 6, "mitigation": "m"},
            {"id": "R02", "name": "Medium risk", "cause": "c", "before": {"L": 3, "I": 3},
             "after": {"L": 1, "I": 3}, "host": "T02", "mitigation_hours": 2, "mitigation": "m"},
        ],
        "milestones": [{"id": "J1", "name": "Fin", "week": 10, "row": "buffer:L1"}],
        "links": [["T02", "T03"]],
        "buffers": {"provenance": "f", "weekly_capacity_hours": 10},
        "scope": [{"domain": "Software", "included": ["A"], "excluded": ["B"]}],
        "render": {"provenance": "f", "gantt_x_unit_cm": 0.3, "gantt_y_unit_chart_cm": 0.4,
                   "gantt_y_unit_title_cm": 0.45, "gantt_right_pad_weeks": 2, "gantt_label_gap_weeks": 3, "matrix_cell_width_cm": 2.0, "matrix_cell_height_cm": 1.0},
    }


class ValidationTests(unittest.TestCase):
    def test_fixture_is_valid(self):
        d = fixture()
        self.assertIs(validate(d), d)

    def test_missing_top_key_is_named(self):
        d = fixture()
        del d["cost"]
        with self.assertRaisesRegex(ProjectPlanError, "'cost'"):
            validate(d)

    def test_unknown_risk_reference_refused(self):
        d = fixture()
        d["tasks"][0]["risks"].append("R99")
        with self.assertRaisesRegex(ProjectPlanError, "R99"):
            validate(d)

    def test_rating_out_of_scale_refused(self):
        d = fixture()
        d["risks"][0]["before"]["L"] = 6
        with self.assertRaisesRegex(ProjectPlanError, "1 to 5"):
            validate(d)

    def test_gap_in_level_bands_refused(self):
        d = fixture()
        d["risk_model"]["levels"][1]["min"] = 6
        with self.assertRaisesRegex(ProjectPlanError, "start at score 5"):
            validate(d)

    def test_task_window_outside_calendar_refused(self):
        d = fixture()
        d["tasks"][1]["end"] = 11
        with self.assertRaisesRegex(ProjectPlanError, "T02"):
            validate(d)

    def test_bool_is_not_a_number(self):
        d = fixture()
        d["cost"]["blended"]["rate"] = True
        with self.assertRaises(ProjectPlanError):
            validate(d)


class ComputeTests(unittest.TestCase):
    def setUp(self):
        self.model = pp_compute.compute(validate(fixture()))

    def test_level_bands(self):
        self.assertEqual(pp_compute.level_of(4, LEVELS)["key"], "faible")
        self.assertEqual(pp_compute.level_of(16, LEVELS)["key"], "eleve")
        self.assertEqual(pp_compute.level_of(20, LEVELS)["key"], "critique")

    def test_mirrored_grid_defect_cannot_happen(self):
        # Negligible impact, almost certain likelihood is score 5: medium, never critical.
        self.assertEqual(pp_compute.level_of(5 * 1, LEVELS)["key"], "moyen")
        # Severe impact, likely is score 20: critical, never medium.
        self.assertEqual(pp_compute.level_of(4 * 5, LEVELS)["key"], "critique")

    def test_contingency_takes_max_level_not_sum(self):
        t01 = next(t for t in self.model["tasks"] if t["id"] == "T01")
        # R01 critical (20) and R02 medium (9): 35 % of 100 h, not 45 %.
        self.assertAlmostEqual(t01["cont_before"], 35.0)
        # After: R01 4 (low) and R02 3 (low): 5 %.
        self.assertAlmostEqual(t01["cont_after"], 5.0)
        self.assertAlmostEqual(t01["mitigation"], 6.0)
        self.assertAlmostEqual(t01["total_after"], 111.0)

    def test_task_without_risk_has_no_contingency(self):
        t03 = next(t for t in self.model["tasks"] if t["id"] == "T03")
        self.assertEqual(t03["cont_before"], 0.0)
        self.assertEqual(t03["total_after"], 20.0)

    def test_totals_add_up(self):
        t = self.model["totals"]
        self.assertAlmostEqual(t["total_after"], t["base"] + t["mitigation"] + t["cont_after"])

    def test_buffer_after_anchor_task(self):
        l1 = next(lot for lot in self.model["lots"] if lot["id"] == "L1")
        self.assertEqual(l1["buffer_start"], 8)  # T02 ends week 7

    def test_buffer_past_calendar_refused(self):
        d = fixture()
        d["buffers"]["weekly_capacity_hours"] = 0.1
        with self.assertRaisesRegex(ProjectPlanError, "buffer"):
            pp_compute.compute(validate(d))

    def test_weekly_load_conserves_hours(self):
        self.assertAlmostEqual(sum(self.model["load"]), self.model["totals"]["total_after"], places=6)

    def test_best_banks_breakeven(self):
        # Remainder of 90 h is cheaper at 160 $/h than a 15 000 $ bank (90 x 160 = 14 400).
        c = pp_compute.best_banks(135 + 90, 135, 15000, 160, 2)
        self.assertEqual((c["banks"], c["cost"]), (1, 29400))
        # Remainder of 100 h is cheaper as a second bank (16 000 > 15 000).
        c = pp_compute.best_banks(135 + 100, 135, 15000, 160, 2)
        self.assertEqual((c["banks"], c["cost"]), (2, 30000))

    def test_session_cap_respected(self):
        c = pp_compute.best_banks(1000, 135, 15000, 160, 2)
        self.assertEqual(c["banks"], 2)
        self.assertAlmostEqual(c["blended_hours"], 730.0)

    def test_method1_flags_cap_overflow(self):
        d = fixture()
        d["tasks"][0]["hours"] = 1000
        m = pp_compute.compute(validate(d))
        self.assertFalse(m["pricing"]["method1"]["fits_sessions"])

    def test_month_spans_cover_calendar(self):
        self.assertEqual(sum(n for _, n in self.model["months"]), 10)

    def test_start_must_be_monday(self):
        d = fixture()
        d["calendar"]["start_monday"] = "2030-01-08"
        with self.assertRaisesRegex(ProjectPlanError, "Monday"):
            pp_compute.compute(validate(d))


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.model = pp_compute.compute(validate(fixture()))

    def test_escape(self):
        self.assertEqual(pp_render.tex("50 % & _x_"), r"50 \% \& \_x\_")

    def test_number_format(self):
        self.assertEqual(pp_render.num(123488, 0), "123,488")
        self.assertEqual(pp_render.num(1101.8), "1,101.8")

    def test_task_names_are_escaped_in_table(self):
        self.assertIn(r"Task 50 \% done", pp_render.render_tasks(self.model))
        self.assertIn(r"Lot one \& co", pp_render.render_tasks(self.model))

    def test_matrix_places_ids_and_colours_by_score(self):
        text = pp_render.render_matrix(self.model, "before")
        self.assertIn("|[fill=ppRiskcritique]| R01", text)
        self.assertIn("|[fill=ppRiskmoyen]| R02", text)
        after = pp_render.render_matrix(self.model, "after")
        self.assertIn("R01'", after)

    def test_gantt_has_buffer_milestone_and_link(self):
        text = pp_render.render_gantt(self.model)
        self.assertIn("pattern=north east lines", text)
        self.assertIn(r"\ganttmilestone", text)
        self.assertIn(r"\ganttlink{T02}{T03}", text)
        self.assertNotIn("\\\\\n\\ganttlink", text.replace(" ", ""))

    def test_overlapping_link_is_skipped_not_drawn(self):
        d = fixture()
        d["links"] = [["T02", "T03"]]
        d["tasks"][2]["start"], d["tasks"][2]["end"] = 6, 8  # T03 starts before T02 ends: overlap
        model = pp_compute.compute(validate(d))
        self.assertNotIn(r"\ganttlink{T02}{T03}", pp_render.render_gantt(model))
        self.assertEqual(pp_render.skipped_links(model), [("T02", "T03")])

    def test_link_crossing_another_bar_is_skipped(self):
        d = fixture()
        d["links"] = [["T01", "T02"]]  # the L0 buffer and the L1 group bar lie between them
        model = pp_compute.compute(validate(d))
        self.assertEqual(pp_render.drawable_links(model), [])
        self.assertIn("T01 to T02", pp_render.render_macros(model))

    def test_end_milestone_label_stays_right_with_padding(self):
        text = pp_render.render_gantt(self.model)
        self.assertIn("]{1}{12}", text)  # 10 weeks + 2 padding weeks
        self.assertNotIn("left=1pt", text)

    def test_close_milestones_put_the_first_label_left(self):
        d = fixture()
        d["milestones"] = [{"id": "J1", "name": "a", "week": 8, "row": "jalons"},
                           {"id": "J2", "name": "b", "week": 9, "row": "jalons"}]
        text = pp_render.render_gantt(pp_compute.compute(validate(d)))
        j1 = text.split("{J1}")[0].rsplit("ganttmilestone", 1)[1]
        j2 = text.split("{J2}")[0].rsplit("ganttmilestone", 1)[1]
        self.assertIn("left=1pt", j1)
        self.assertIn("right=1pt", j2)
        self.assertIn("Milestones", text)

    def test_period_and_gap_macros_follow_the_data(self):
        text = pp_render.render_macros(self.model)
        self.assertIn(r"\newcommand{\ppDebut}{January 2030}", text)
        self.assertIn(r"\newcommand{\ppFin}{March 2030}", text)  # Friday of week 10 = 2030-03-15
        t = self.model["totals"]
        sens = "more" if t["total_after"] > t["total_before"] else "less"
        self.assertIn(r"\newcommand{\ppSensEcart}{" + sens + "}", text)
        self.assertIn(r"\newcommand{\ppDebitCode}{not measured}", text)

    def test_method_one_comparison_wording_follows_sign(self):
        model = pp_compute.compute(validate(fixture()))
        p = model["pricing"]
        text = pp_render.render_macros(model)
        diff = p["method1"]["cost"] - p["hybrid"]["cost"]
        expected = ("less" if diff > 0 else "the same amount" if diff == 0 else "more")
        line = next(x for x in text.splitlines() if "ppComparaisonMethodeUn" in x)
        self.assertIn(expected, line)
        self.assertNotIn("{0~", line)

    def test_optimum_gap_wording_follows_the_numbers(self):
        model = pp_compute.compute(validate(fixture()))
        p = model["pricing"]
        line = next(x for x in pp_render.render_macros(model).splitlines() if "ppEcartOptimum" in x)
        if p["hybrid"]["cost"] == p["unconstrained"]["cost"]:
            self.assertIn("the same amount", line)
            self.assertNotIn("exact multiple", line)
        else:
            self.assertIn("exact multiple of 135~h", line)
        p["hybrid"]["cost"] = p["unconstrained"]["cost"] + 160  # force a gap: wording must change
        line = next(x for x in pp_render.render_macros(model).splitlines() if "ppEcartOptimum" in x)
        self.assertIn("160~\\$ less", line)
        self.assertIn(r"\newcommand{\ppHeuresBanque}{135}", pp_render.render_macros(model))

    def test_local_code_task_is_marked(self):
        text = pp_render.render_tasks(self.model)
        self.assertIn(r"\textbf{T02}$^\dagger$", text)
        self.assertNotIn(r"\textbf{T01}$^\dagger$", text)
        self.assertIn("Locally coded task", text)

    def test_local_code_must_be_bool(self):
        d = fixture()
        d["tasks"][0]["local_code"] = "oui"
        with self.assertRaisesRegex(ProjectPlanError, "local_code"):
            validate(d)

    def test_macros_are_letters_only(self):
        for line in pp_render.render_macros(self.model).splitlines()[1:]:
            name = line.split("{")[1].lstrip("\\").rstrip("}")
            self.assertTrue(name.isalpha(), name)


class BillingIncrementTests(unittest.TestCase):
    """Hours are billed by the quarter hour, a started quarter billed from its first minute."""

    def quarters(self, x: float) -> bool:
        return abs(x / 0.25 - round(x / 0.25)) < 1e-9

    def test_contingency_rounds_up_to_the_next_quarter(self):
        d = fixture()
        d["tasks"][1]["hours"] = 41  # faible after mitigation: 5 % of 41 = 2.05 h
        model = pp_compute.compute(validate(d))
        t02 = next(t for t in model["tasks"] if t["id"] == "T02")
        self.assertEqual(t02["cont_after"], 2.25)
        self.assertEqual(pp_compute.bill_up(2.0, 0.25), 2.0)  # a whole quarter is not raised
        self.assertEqual(pp_compute.bill_up(0.01, 0.25), 0.25)  # first minute bills a quarter

    def test_every_hour_of_the_model_is_a_quarter(self):
        d = fixture()
        d["tasks"][0]["hours"] = 37.75
        model = pp_compute.compute(validate(d))
        values = [v for t in model["tasks"] for v in
                  (t["base"], t["mitigation"], t["cont_before"], t["cont_after"], t["total_before"], t["total_after"])]
        values += [v for lot in model["lots"] for v in (lot["cont_after"], lot["total_after"])]
        values += [v for s in model["sessions"] for v in (s["hours"], s["peak_week"], s["blended_hours"])]
        values += [model["totals"][k] for k in ("base", "mitigation", "cont_after", "total_after")]
        self.assertTrue(all(self.quarters(v) for v in values), values)

    def test_tables_add_up_exactly(self):
        d = fixture()
        d["tasks"][0]["hours"] = 37.75
        model = pp_compute.compute(validate(d))
        t = model["totals"]
        self.assertEqual(sum(x["total_after"] for x in model["tasks"]), t["total_after"])
        self.assertEqual(sum(lot["total_after"] for lot in model["lots"]), t["total_after"])
        self.assertEqual(sum(s["hours"] for s in model["sessions"]), t["total_after"])

    def test_apportion_keeps_the_total_and_follows_shares(self):
        parts = pp_compute.apportion([1.1, 2.2, 3.3], 6.5, 0.25)
        self.assertEqual(sum(parts), 6.5)
        self.assertTrue(all(self.quarters(p) for p in parts))
        self.assertEqual(parts, sorted(parts))
        with self.assertRaisesRegex(ProjectPlanError, "multiple"):
            pp_compute.apportion([1.0, 1.0], 2.1, 0.25)

    def test_hour_not_a_quarter_is_refused(self):
        d = fixture()
        d["tasks"][0]["hours"] = 10.1
        with self.assertRaisesRegex(ProjectPlanError, "billing increment"):
            validate(d)
        d = fixture()
        d["risks"][0]["mitigation_hours"] = 0.3
        with self.assertRaisesRegex(ProjectPlanError, "mitigation_hours"):
            validate(d)

    def test_missing_increment_is_named(self):
        d = fixture()
        del d["cost"]["billing_increment_hours"]
        with self.assertRaisesRegex(ProjectPlanError, "billing_increment_hours"):
            validate(d)

    def test_hour_formats(self):
        self.assertEqual(pp_render.hrs(10.5), "10.50")
        self.assertEqual(pp_render.hrs(14), "14.00")
        self.assertEqual(pp_render.hrs_txt(261.0), "261")
        self.assertEqual(pp_render.hrs_txt(93.75), "93.75")

    def test_no_tenth_of_an_hour_in_hour_tables(self):
        d = fixture()
        d["tasks"][1]["hours"] = 41
        model = pp_compute.compute(validate(d))
        import re
        tenth = re.compile(r"(?<![\d.])\d+\.\d(?!\d)(?![a-zA-Z{}\\])")  # layout dims (4.4cm, 0.9}) are not hours
        for render in (pp_render.render_tasks, pp_render.render_task_hours, pp_render.render_sessions,
                       pp_render.render_costs, pp_render.render_contingency):
            self.assertIsNone(tenth.search(render(model)), render.__name__)
        self.assertIsNotNone(tenth.search("Total 2.4 h"))  # the finder can fail


class ClientAndImprovementTests(unittest.TestCase):
    def test_client_tasks_sum_and_table(self):
        d = fixture()
        d["client_tasks"] = [
            {"id": "C01", "name": "Purchase of hardware", "replaces": "T01", "hours_removed": 12, "note": "n"},
            {"id": "C02", "name": "Tests & tracking", "replaces": "T02", "hours_removed": 8.5, "note": "n"},
        ]
        model = pp_compute.compute(validate(d))
        self.assertAlmostEqual(model["totals"]["client_hours_removed"], 20.5)
        text = pp_render.render_client_tasks(model)
        self.assertIn(r"Tests \& tracking", text)
        self.assertIn("20.50", text)
        self.assertIn(r"\newcommand{\ppHeuresClient}{20.50}", pp_render.render_macros(model))

    def test_absent_blocks_render_explicit_none(self):
        model = pp_compute.compute(validate(fixture()))
        self.assertIn("No task entrusted", pp_render.render_client_tasks(model))
        self.assertIn("No improvement postponed", pp_render.render_improvements(model))
        self.assertEqual(model["totals"]["client_hours_removed"], 0.0)

    def test_client_task_replacing_unknown_task_refused(self):
        d = fixture()
        d["client_tasks"] = [{"id": "C01", "name": "x", "replaces": "T99", "hours_removed": 1, "note": "n"}]
        with self.assertRaisesRegex(ProjectPlanError, "T99"):
            validate(d)

    def test_negative_hours_removed_refused(self):
        d = fixture()
        d["client_tasks"] = [{"id": "C01", "name": "x", "replaces": "T01", "hours_removed": -2, "note": "n"}]
        with self.assertRaisesRegex(ProjectPlanError, "hours_removed"):
            validate(d)

    def test_improvement_needs_a_reason(self):
        d = fixture()
        d["improvements"] = [{"name": "Six methods"}]
        with self.assertRaisesRegex(ProjectPlanError, "reason"):
            validate(d)

    def test_improvement_hours_column_and_total(self):
        d = fixture()
        d["improvements"] = [{"name": "A", "reason": "r", "hours": 12},
                             {"name": "B", "reason": "r"}]
        model = pp_compute.compute(validate(d))
        text = pp_render.render_improvements(model)
        self.assertIn("Indicative total", text)
        self.assertIn("n.a.", text)
        self.assertAlmostEqual(model["totals"]["improvement_hours"], 12.0)

    def test_improvement_negative_hours_refused(self):
        d = fixture()
        d["improvements"] = [{"name": "A", "reason": "r", "hours": -1}]
        with self.assertRaisesRegex(ProjectPlanError, "hours"):
            validate(d)

    def test_task_hours_table_matches_totals(self):
        model = pp_compute.compute(validate(fixture()))
        text = pp_render.render_task_hours(model)
        self.assertIn(pp_render.hrs(model["totals"]["total_after"]), text)
        self.assertIn(r"\textbf{T02}$^\dagger$", text)
        self.assertNotIn("Cont.", text)  # no risk columns in the client-facing table

    def test_improvements_numbered(self):
        d = fixture()
        d["improvements"] = [{"name": "A", "reason": "r"}, {"name": "B", "reason": "r"}]
        text = pp_render.render_improvements(pp_compute.compute(validate(d)))
        self.assertIn(r"\textbf{A2}", text)


class AssetTests(unittest.TestCase):
    ASSETS = HERE.parent.parent / "assets"

    def test_example_data_validates_and_renders(self):
        model = pp_compute.compute(pp_model_load(self.ASSETS / "example_project.json"))
        self.assertGreater(model["totals"]["total_after"], 0)
        with tempfile.TemporaryDirectory() as tmp:
            names = pp_render.write_all(model, Path(tmp))
            self.assertIn("gantt.tex", names)

    def test_templates_input_only_rendered_fragments(self):
        import re
        # normes.tex is written by the engineering-standards skill, not by this one.
        known = set(pp_render.FRAGMENTS) | {"normes.tex"}
        for tpl in ("gantt_template.tex", "risks_template.tex", "submission_template.tex"):
            text = (self.ASSETS / tpl).read_text(encoding="utf-8")
            used = set(re.findall(r"\\input\{generated/([a-z_]+\.tex)\}", text))
            self.assertTrue(used, tpl)
            self.assertLessEqual(used, known, tpl)
            self.assertIn("babel", text.split("usetikzlibrary", 1)[1].split("}", 1)[0], tpl)

    def test_submission_calls_engineering_standards(self):
        text = (self.ASSETS / "submission_template.tex").read_text(encoding="utf-8")
        self.assertIn(r"\IfFileExists{generated/normes.tex}", text)  # compiles before the standards exist
        self.assertIn("engineering-standards", text)
        refs = text.index(r"\bibliography{normes}")
        self.assertGreater(refs, text.index(r"\section{Conclusion}"))  # references after the conclusion
        skill = (self.ASSETS.parent / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("invoke the `engineering-standards` skill", skill)


class CliTests(unittest.TestCase):
    def _data_file(self, tmp: Path, data: dict) -> Path:
        p = tmp / "project.json"
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return p

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "gen"
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = project_plan.main(["render", str(self._data_file(Path(tmp), fixture())),
                                          "--out", str(out), "--dry-run"])
            self.assertEqual(code, 0)
            self.assertFalse(out.exists())
            self.assertTrue(json.loads(buf.getvalue())["dry_run"])

    def test_render_writes_every_fragment(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "gen"
            with redirect_stdout(io.StringIO()):
                code = project_plan.main(["render", str(self._data_file(Path(tmp), fixture())), "--out", str(out)])
            self.assertEqual(code, 0)
            self.assertEqual(sorted(p.name for p in out.iterdir()), sorted(pp_render.FRAGMENTS))

    def test_invalid_file_is_refusal_exit_2(self):
        d = fixture()
        del d["tasks"][0]["hours"]
        with tempfile.TemporaryDirectory() as tmp:
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = project_plan.main(["validate", str(self._data_file(Path(tmp), d))])
            self.assertEqual(code, 2)
            self.assertIn("hours", json.loads(buf.getvalue())["refused"])

    def test_missing_file_is_refusal(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(project_plan.main(["validate", "absent_file.json"]), 2)



class ConfigScaleTests(unittest.TestCase):
    """SCALE moves to config/project-plan.json (Issue #139, owner decision 2)."""

    def _write_config(self, tmp, payload):
        d = Path(tmp) / "config"
        d.mkdir(parents=True, exist_ok=True)
        p = d / "project-plan.json"
        p.write_text(json.dumps(payload), encoding="utf-8")
        return p

    def test_scale_key_missing_refused_naming_key_and_file(self):
        import pp_model
        with tempfile.TemporaryDirectory() as tmp:
            p = self._write_config(tmp, {"other": {"value": 1, "provenance": "x"}})
            with self.assertRaisesRegex(ProjectPlanError, "scale"):
                pp_model.load_config(p)
            try:
                pp_model.load_config(p)
            except ProjectPlanError as exc:
                self.assertIn("project-plan.json", str(exc))

    def test_scale_value_needs_provenance(self):
        import pp_model
        with tempfile.TemporaryDirectory() as tmp:
            p = self._write_config(tmp, {"scale": {"value": 5}})
            with self.assertRaisesRegex(ProjectPlanError, "provenance"):
                pp_model.load_config(p)

    def test_label_lists_checked_against_config_scale(self):
        # the refusal quotes the CONFIG value, not a code literal: plant 4, feed 5 labels.
        import pp_model
        saved = pp_model._config_cache
        try:
            pp_model._config_cache = {"scale": 4}
            data = fixture()
            data["risk_model"]["likelihood_labels"] = ["a", "b", "c", "d", "e"]
            with self.assertRaisesRegex(ProjectPlanError, "must hold 4 labels"):
                validate(data)
        finally:
            pp_model._config_cache = saved

    def test_default_config_is_the_5_grid(self):
        import pp_model
        self.assertEqual(pp_model.scale(), 5)


class IdentTests(unittest.TestCase):
    """Ids reach LaTeX node and colour names: they must be bare identifiers (review 2026-12-19)."""

    def test_lot_id_with_special_char_refused(self):
        data = fixture()
        data["lots"][1]["id"] = "L1:2"
        with self.assertRaisesRegex(ProjectPlanError, "L1:2"):
            validate(data)

    def test_level_key_with_space_refused(self):
        data = fixture()
        data["risk_model"]["levels"][2]["key"] = "el eve"
        with self.assertRaisesRegex(ProjectPlanError, "key"):
            validate(data)

    def test_grade_label_with_latex_special_refused(self):
        data = fixture()
        data["risk_model"]["grades"][0]["label"] = "A%"
        with self.assertRaisesRegex(ProjectPlanError, "label"):
            validate(data)

    def test_valid_fixture_ids_pass(self):
        validate(fixture())

class RgbTests(unittest.TestCase):
    """rgb values reach \\definecolor raw: they must be three ints 0..255
    (R35 review round 1 finding, 2026-12-19, fixed test-first per R20)."""

    def test_rgb_string_component_refused(self):
        data = fixture()
        data["risk_model"]["levels"][0]["rgb"] = ["1}\\color{red}x", 0, 0]
        with self.assertRaisesRegex(ProjectPlanError, "rgb"):
            validate(data)

    def test_rgb_wrong_length_refused(self):
        data = fixture()
        data["lots"][0]["rgb"] = [10, 20]
        with self.assertRaisesRegex(ProjectPlanError, "rgb"):
            validate(data)

    def test_rgb_out_of_range_refused(self):
        data = fixture()
        data["risk_model"]["levels"][2]["rgb"] = [256, 0, 0]
        with self.assertRaisesRegex(ProjectPlanError, "rgb"):
            validate(data)

    def test_rgb_bool_refused(self):
        data = fixture()
        data["lots"][1]["rgb"] = [True, 0, 0]
        with self.assertRaises(ProjectPlanError):
            validate(data)

    def test_valid_rgb_passes(self):
        d = fixture()
        self.assertIs(validate(d), d)

if __name__ == "__main__":
    unittest.main()
