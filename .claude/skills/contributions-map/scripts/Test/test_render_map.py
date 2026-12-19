# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Tests For The Map Renderers — Task 4 Of The Plan."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from axes import Compute_Layout  # noqa: E402
from coverage import Match_Coverage  # noqa: E402
from map_common import Corpus, FutureWork, Group_Concept_Tokens, Normalize_Text, Paper, Stem_Word  # noqa: E402
from render_map import Write_All_Outputs  # noqa: E402


def Build_Sample_Inputs():
    """Build A Sample Corpus, Coverage And Layout For Rendering."""
    papers = {
        "smith2021": Paper(citekey="smith2021", year=2021, contribution_status="ok"),
        "smith2024": Paper(
            citekey="smith2024",
            year=2024,
            contribution_status="ok",
            title="Multi-contact grasp control with haptic feedback.",
            sentences=[
                {
                    "kind": "method",
                    "marker": "we propose",
                    "position": 12,
                    "text": "We propose a multi-contact grasp controller.",
                }
            ],
        ),
        "jones2022": Paper(
            citekey="jones2022", year=2022, contribution_status="unreadable"
        ),
    }
    future_works = [
        FutureWork(
            fw_id="fw_a",
            citekey="smith2021",
            year=2021,
            statement="Propose a multi-contact grasp controller for real robots.",
            category="control",
            effort=3,
            impact=4,
        ),
        FutureWork(
            fw_id="fw_d",
            citekey="smith2021",
            year=2021,
            statement="Déployer le contrôleur sur un rover lunaire — café \\ test.",
            category="deployment",
            effort=5,
            impact=2,
        ),
    ]
    corpus = Corpus(papers=papers, future_works=future_works, contributions={})
    coverage = Match_Coverage(corpus)
    layout = Compute_Layout(corpus, coverage)
    return corpus, coverage, layout


def Check_Write_All_Outputs_MarksUncoveredRedAndLinksSource(tmp_path):
    # Numbers, single letters and article section headings are not
    # concepts: they never reach the map's concept nodes.
    assert Normalize_Text("Abstract 202 e grasp controller") == "grasp controller"
    assert Normalize_Text("Introduction Methodology Conclusion Limitations") == ""
    assert Normalize_Text("Results 18 discussion references") == ""
    # Similar terms group together: plurals, verb forms and adverbs
    # share one stem, while merely similar words stay apart.
    assert Stem_Word("networks") == Stem_Word("network")
    assert Stem_Word("clustering") == Stem_Word("cluster")
    assert Stem_Word("topologies") == Stem_Word("topology")
    assert Stem_Word("proposed") == Stem_Word("propose")
    assert Stem_Word("provided") == Stem_Word("provides")
    assert Stem_Word("contraction") != Stem_Word("contradiction")
    assert Stem_Word("control") != Stem_Word("controller")
    # Grouping keeps only concepts shared by at least two nodes, with
    # one node per stem and the most frequent word as its label.
    # Generic words are not concepts: "all", "future", "work", "main",
    # "paper", "where", "approach" (and their variants) are dropped
    # even when shared by several nodes.
    grouped = Group_Concept_Tokens(
        {
            "a": ["network", "grasp", "future", "work", "paper", "approach", "all"],
            "b": ["networks", "grasp", "future", "work", "main", "where", "using"],
            "c": ["rover"],
        }
    )
    assert [(stem, label) for stem, label, _ in grouped] == [
        ("grasp", "grasp"),
        ("network", "network"),
    ]
    # A concept is useful only when it is tied to at least one future
    # work: a word shared by two papers only is not a concept for the
    # map, even when it is shared. The language model drafts potential
    # contributions from the future-work text and its concepts, so a
    # paper-only concept would let it invent.
    grouped_fw = Group_Concept_Tokens(
        {
            "fw_a": ["network", "grasp"],
            "fw_b": ["networks", "grasp"],
            "paper_c": ["network", "rover"],
            "paper_d": ["rover", "sensor"],
        },
        future_work_ids={"fw_a", "fw_b"},
    )
    assert [(stem, label) for stem, label, _ in grouped_fw] == [
        ("grasp", "grasp"),
        ("network", "network"),
    ]
    paths = Write_All_Outputs(*Build_Sample_Inputs(), "sample", tmp_path)
    html = (tmp_path / paths["html"]).read_text(encoding="utf-8")
    assert "uncovered" in html and "smith2024" in html
    assert "caf" in html  # accented verbatim survives the HTML escape
    # The viewer draws the map with JavaScript, so the verbatim source
    # sentences also stay as a static table: the row is the link target
    # and the status is written as text, never by colour alone.
    assert 'id="fw_d"' in html
    # The detail popup reads its full text from the map JSON: every node
    # carries the fields it needs (paper title and year, future-work
    # year and category, contribution position).
    import json

    map_json = json.loads((tmp_path / paths["json"]).read_text(encoding="utf-8"))
    nodes_by_id = {node["id"]: node for node in map_json["nodes"]}
    assert nodes_by_id["smith2024"]["title"] == (
        "Multi-contact grasp control with haptic feedback."
    )
    assert nodes_by_id["smith2024"]["year"] == 2024
    assert nodes_by_id["fw_a"]["year"] == 2021
    assert nodes_by_id["fw_a"]["category"] == "control"
    contribution = next(
        node for node in map_json["nodes"] if node["type"] == "contribution"
    )
    assert contribution["position"] == 12
    # The HTML is the interactive viewer: no placeholder is left, the
    # saved-layout key carries the basename, and the controls exist.
    assert "__MAP_" not in html
    assert "sample" in html and "Research map" in html
    assert 'const STORE_KEY = "cmv-map-layout-v2:" + "sample";' in html
    assert 'id="settings-panel"' in html and 'id="gear-btn"' in html
    assert "arr-rotate" in html and 'addEventListener("dblclick"' in html
    assert "<rect" not in html.split("settings-panel")[0]  # no static SVG map
    # The data block the page parses is exactly the saved JSON map.
    data_line = next(
        line for line in html.splitlines() if line.startswith("const DATA = ")
    )
    assert json.loads(data_line[len("const DATA = "):-1]) == map_json
    # A verbatim sentence holding </script> must not end the data block.
    from viewer import Apply_Covering, Build_Interactive_Html

    hostile_map = {"nodes": [{"id": "x", "type": "paper", "label": "</script><b>"}], "edges": []}
    hostile_html = Build_Interactive_Html(hostile_map, "t </script>", "sample")
    assert "</script><b>" not in hostile_html
    # Covering: the final status is the agent's judgement, so the
    # candidate status of the sample is finalised first.
    final_map = json.loads(json.dumps(map_json))
    for node in final_map["nodes"]:
        if node["status"] == "candidate-covered":
            node["status"] = "covered"
    covering = {"fw_a": "contribution_smith2024_12_0"}
    rerouted = Apply_Covering(json.loads(json.dumps(final_map)), covering)
    assert {
        "source": "contribution_smith2024_12_0",
        "target": "fw_a",
        "type": "covers",
    } in rerouted["edges"]
    for bad_covering, named in (
        ({"fw_a": "smith2024"}, "fw_a"),  # a paper, not a contribution
        ({"fw_a": "contribution_nothere_1_0"}, "fw_a"),  # unknown node
        ({"fw_d": "contribution_smith2024_12_0"}, "fw_d"),  # no covers edge
    ):
        with unittest.TestCase().assertRaisesRegex(ValueError, named):
            Apply_Covering(json.loads(json.dumps(final_map)), bad_covering)
    # A covering sentence of another paper than the edge's target would
    # join the arrow to the wrong cloud.
    crossed_map = json.loads(json.dumps(final_map))
    crossed_map["nodes"] += [
        {"id": "lee2024", "type": "paper", "citekey": "lee2024", "label": "lee2024", "year": 2024, "status": "ok"},
        {"id": "contribution_lee2024_1_0", "type": "contribution", "citekey": "lee2024", "label": "We validate it.", "status": "ok"},
    ]
    with unittest.TestCase().assertRaisesRegex(ValueError, "fw_a"):
        Apply_Covering(crossed_map, {"fw_a": "contribution_lee2024_1_0"})
    # Write_All_Outputs takes the covering mapping on final coverage rows.
    from dataclasses import replace

    corpus, coverage, layout = Build_Sample_Inputs()
    final_rows = [
        replace(row, status="covered") if row.status == "candidate-covered" else row
        for row in coverage
    ]
    paths_covered = Write_All_Outputs(
        corpus, final_rows, layout, "sample", tmp_path, covering=covering
    )
    assert "contribution_smith2024_12_0" in (tmp_path / paths_covered["html"]).read_text(
        encoding="utf-8"
    )


def Check_Write_All_Outputs_ConvertsDrawioToTikZ(tmp_path):
    paths = Write_All_Outputs(*Build_Sample_Inputs(), "sample", tmp_path)
    assert (tmp_path / paths["drawio"]).exists()
    tex = (tmp_path / paths["tex"]).read_text(encoding="utf-8")
    assert "\\label{fig:research-map}" in tex
    assert "smith2024" in tex  # citekey survives the drawio2tikz conversion
    assert "\\textbackslash" in tex  # backslash is escaped, not lost


class TestWriteAllOutputs(unittest.TestCase):
    """Run Each Check In A Fresh Temporary Directory (No Pytest Fixture)."""

    def test_Write_All_Outputs_MarksUncoveredRedAndLinksSource(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            Check_Write_All_Outputs_MarksUncoveredRedAndLinksSource(Path(tmp_dir))

    def test_Write_All_Outputs_ConvertsDrawioToTikZ(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            Check_Write_All_Outputs_ConvertsDrawioToTikZ(Path(tmp_dir))


if __name__ == "__main__":
    unittest.main()
