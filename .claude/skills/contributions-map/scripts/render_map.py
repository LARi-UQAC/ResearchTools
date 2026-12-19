# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Render The Research Map As JSON, HTML, Drawio And TikZ.

# WriteAllOutputs — Render The Map In Every Output Format

Outputs are deterministic and derived only from the merged corpus, the
coverage proposals and the layout. The TikZ fragment is produced by the
existing ``drawio2tikz`` skill (imported from the sibling skill folder,
never shelled out, never re-implemented): this module writes the
``.drawio`` file and converts it with that skill's own converter. TikZ
escaping is therefore ``drawio2tikz.tex_escape`` — this module ships no
escaping function of its own.

The four files are written only once the TikZ conversion has succeeded,
so a failed conversion never leaves partial outputs on disk.
"""

import html
import importlib.util
import json
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from map_common import Collect_Node_Tokens, Group_Concept_Tokens, Validate_Basename

# StatusFillColours — Fill Colour Per Coverage Status (Text Label Always Shown)
STATUS_FILL_COLOURS = {
    "uncovered": "#f8cecc",
    "candidate-covered": "#d5e8d4",
    "covered": "#d5e8d4",
    "candidate-partial": "#ffe6cc",
    "partially-covered": "#ffe6cc",
    "unjudgeable": "#f5f5f5",
}
PAPER_FILL_COLOUR = "#dae8fc"
AXIS_FILL_COLOUR = "#e1d5e7"
DRAWIO_DIAGRAM_NAME = "Research Map"
DRAWIO_SCALE = 120.0
DRAWIO_OFFSET_X = 400.0
DRAWIO_OFFSET_Y = 300.0
SVG_WIDTH = 900
SVG_HEIGHT = 700
SVG_MARGIN = 40


def Write_All_Outputs(corpus, coverage, layout, basename, out_dir):
    """Write The JSON Map, HTML Map, Drawio File And TikZ Fragment."""
    Validate_Basename(basename)
    output_directory = Path(out_dir)
    output_directory.mkdir(parents=True, exist_ok=True)
    status_by_future_work = {
        coverage_row.fw_id: coverage_row.status for coverage_row in coverage
    }
    points = _Points_With_Fallbacks(corpus, layout)
    json_data = _Build_Json_Map(corpus, coverage, layout, status_by_future_work, points)
    json_text = json.dumps(json_data, indent=2, ensure_ascii=False)
    html_text = _Build_Html_Map(corpus, coverage, layout, status_by_future_work, points)
    drawio_text = _Build_Drawio_Text(
        corpus, coverage, layout, status_by_future_work, points
    )
    with tempfile.TemporaryDirectory() as temporary_directory:
        temporary_drawio = Path(temporary_directory) / "research_map.drawio"
        temporary_drawio.write_text(drawio_text, encoding="utf-8")
        tex_text = _Convert_Drawio_To_TikZ(temporary_drawio)
    json_name = "%s_research_map.json" % basename
    html_name = "%s_research_map.html" % basename
    drawio_name = "%s_research_map.drawio" % basename
    tex_name = "%s_research_map.tex" % basename
    (output_directory / json_name).write_text(json_text, encoding="utf-8")
    (output_directory / html_name).write_text(html_text, encoding="utf-8")
    (output_directory / drawio_name).write_text(drawio_text, encoding="utf-8")
    (output_directory / tex_name).write_text(tex_text, encoding="utf-8")
    return {"json": json_name, "html": html_name, "drawio": drawio_name, "tex": tex_name}


def _Points_With_Fallbacks(corpus, layout):
    """Return A Coordinate For Every Node, Including Unplaced Papers.

    Papers without layout points (no tokens — unreadable papers, for
    example) are placed on a deterministic row below the map instead of
    piling up at (0, 0), so every renderer shows them in the same place.
    """
    points = dict(layout.points)
    placed_xs = [point[0] for point in points.values()]
    placed_ys = [point[1] for point in points.values()]
    min_x = min(placed_xs, default=0.0)
    max_x = max(placed_xs, default=0.0)
    min_y = min(placed_ys, default=0.0)
    missing_ids = [
        node_id
        for node_id in list(corpus.papers) + [fw.fw_id for fw in corpus.future_works]
        if node_id not in points
    ]
    for index, node_id in enumerate(sorted(missing_ids)):
        fraction = (index + 1) / (len(missing_ids) + 1)
        points[node_id] = (min_x + fraction * (max_x - min_x or 1.0), min_y - 1.5)
    # StaggerDuplicates — Nodes Sharing One Point Are Offset, Never Superimposed
    seen_coordinates = {}
    for node_id in sorted(points):
        point = points[node_id]
        duplicate_count = seen_coordinates.get(point, 0)
        if duplicate_count:
            points[node_id] = (point[0], point[1] + 0.15 * duplicate_count)
        seen_coordinates[point] = duplicate_count + 1
    return points


def _Build_Json_Map(corpus, coverage, layout, status_by_future_work, points):
    """Build The Machine-Readable Map: Nodes, Typed Edges, Coordinates."""
    nodes = []
    edges = []
    for future_work in corpus.future_works:
        point = points.get(future_work.fw_id, (0.0, 0.0))
        nodes.append(
            {
                "id": future_work.fw_id,
                "type": "future_work",
                "citekey": future_work.citekey,
                "label": future_work.statement,
                "status": status_by_future_work.get(future_work.fw_id, "unjudgeable"),
                "year": future_work.year,
                "category": future_work.category,
                "x": point[0],
                "y": point[1],
            }
        )
    for paper in corpus.papers.values():
        point = points.get(paper.citekey, (0.0, 0.0))
        nodes.append(
            {
                "id": paper.citekey,
                "type": "paper",
                "citekey": paper.citekey,
                "label": paper.citekey,
                "status": paper.contribution_status,
                "title": paper.title,
                "year": paper.year,
                "x": point[0],
                "y": point[1],
            }
        )
        for sentence_index, sentence in enumerate(paper.sentences):
            if not isinstance(sentence, dict):
                continue
            position = sentence.get("position", "")
            if position == "" or position is None:
                position = "nopos"
            # The enumeration index is always part of the id, so two
            # sentences sharing one position still get distinct ids.
            contribution_id = "contribution_%s_%s_%d" % (
                paper.citekey,
                position,
                sentence_index,
            )
            nodes.append(
                {
                    "id": contribution_id,
                    "type": "contribution",
                    "citekey": paper.citekey,
                    "label": sentence.get("text", ""),
                    "status": paper.contribution_status,
                    "position": position,
                    "x": point[0],
                    "y": point[1],
                }
            )
            edges.append(
                {
                    "source": contribution_id,
                    "target": paper.citekey,
                    "type": "belongs-to",
                }
            )
    node_tokens = Collect_Node_Tokens(corpus)
    # Concepts are grouped by stem (networks/network -> one node) and
    # kept only when shared by at least two nodes, so the map shows the
    # shared vocabulary of the corpus, not every one-off word. Only
    # concepts tied to at least one future work are kept: they are the
    # vocabulary for drafting potential contributions, clearly separated
    # from paper-only words.
    future_work_ids = {future_work.fw_id for future_work in corpus.future_works}
    grouped_concepts = Group_Concept_Tokens(node_tokens, future_work_ids)
    for stem, display_label, member_node_ids in grouped_concepts:
        member_points = [
            points.get(node_id, (0.0, 0.0)) for node_id in member_node_ids
        ]
        centroid = (
            sum(point[0] for point in member_points) / max(len(member_points), 1),
            sum(point[1] for point in member_points) / max(len(member_points), 1),
        )
        nodes.append(
            {
                "id": "concept_%s" % stem,
                "type": "concept",
                "citekey": "",
                "label": display_label,
                "status": "",
                "x": centroid[0],
                "y": centroid[1],
            }
        )
    for axis_index, axis in enumerate(layout.axes):
        member_points = [
            points.get(node_id, (0.0, 0.0)) for node_id in axis.node_ids
        ]
        centroid = (
            sum(point[0] for point in member_points) / max(len(member_points), 1),
            sum(point[1] for point in member_points) / max(len(member_points), 1),
        )
        nodes.append(
            {
                "id": "axis_%d" % axis_index,
                "type": "axis",
                "citekey": "",
                "label": " ".join(axis.name_hint_terms),
                "status": "",
                "x": centroid[0],
                "y": centroid[1],
            }
        )
        for node_id in axis.node_ids:
            edges.append(
                {"source": node_id, "target": "axis_%d" % axis_index, "type": "belongs-to"}
            )
        for stem, display_label, member_node_ids in grouped_concepts:
            if any(node_id in axis.node_ids for node_id in member_node_ids):
                edges.append(
                    {
                        "source": "concept_%s" % stem,
                        "target": "axis_%d" % axis_index,
                        "type": "belongs-to",
                    }
                )
    for coverage_row in coverage:
        if not coverage_row.contribution_citekey:
            continue
        edge_type = (
            "covers"
            if coverage_row.status in ("candidate-covered", "covered")
            else "partially-covers"
        )
        edges.append(
            {
                "source": coverage_row.fw_id,
                "target": coverage_row.contribution_citekey,
                "type": edge_type,
            }
        )
    for overlap in layout.overlaps:
        edges.append(
            {
                "source": "axis_%d" % overlap.axis_a,
                "target": "axis_%d" % overlap.axis_b,
                "type": "overlaps",
            }
        )
    return {"nodes": nodes, "edges": edges}


def _Build_Html_Map(corpus, coverage, layout, status_by_future_work, points):
    """Build A Standalone HTML Map: SVG With Zones, Nodes, Edges, Links."""
    svg_points = _Normalize_Points_For_Svg(points)
    svg_parts = []
    for axis_index, axis in enumerate(layout.axes):
        member_svg_points = [
            svg_points.get(node_id, (SVG_MARGIN, SVG_MARGIN))
            for node_id in axis.node_ids
        ]
        min_x = min(point[0] for point in member_svg_points) - 30
        max_x = max(point[0] for point in member_svg_points) + 30
        min_y = min(point[1] for point in member_svg_points) - 30
        max_y = max(point[1] for point in member_svg_points) + 30
        svg_parts.append(
            '<rect x="%d" y="%d" width="%d" height="%d" fill="%s" fill-opacity="0.35" stroke="#8e6bb5" stroke-dasharray="5,3" rx="10" />'
            % (min_x, min_y, max_x - min_x, max_y - min_y, AXIS_FILL_COLOUR)
        )
        svg_parts.append(
            '<text x="%d" y="%d" font-size="13" font-weight="bold" fill="#5b3a8a">Axis %d: %s</text>'
            % (min_x + 6, min_y + 18, axis_index + 1, html.escape(" ".join(axis.name_hint_terms)))
        )
    for coverage_row in coverage:
        if not coverage_row.contribution_citekey:
            continue
        source_point = svg_points.get(coverage_row.fw_id)
        target_point = svg_points.get(coverage_row.contribution_citekey)
        if not source_point or not target_point:
            continue
        stroke_colour = (
            "#4d9e4d"
            if coverage_row.status in ("candidate-covered", "covered")
            else "#e8912d"
        )
        dash = (
            ""
            if coverage_row.status in ("candidate-covered", "covered")
            else ' stroke-dasharray="5,3"'
        )
        svg_parts.append(
            '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="2"%s />'
            % (source_point[0], source_point[1], target_point[0], target_point[1], stroke_colour, dash)
        )
    for paper in corpus.papers.values():
        svg_x, svg_y = svg_points.get(paper.citekey, (SVG_MARGIN, SVG_MARGIN))
        svg_parts.append(
            '<rect x="%d" y="%d" width="12" height="12" fill="%s" stroke="#333333"><title>%s</title></rect>'
            % (svg_x - 6, svg_y - 6, PAPER_FILL_COLOUR, html.escape(paper.citekey))
        )
        svg_parts.append(
            '<text x="%d" y="%d" font-size="11">%s</text>'
            % (svg_x + 9, svg_y + 4, html.escape(paper.citekey))
        )
    for future_work in corpus.future_works:
        svg_x, svg_y = svg_points.get(future_work.fw_id, (SVG_MARGIN, SVG_MARGIN))
        status = status_by_future_work.get(future_work.fw_id, "unjudgeable")
        fill_colour = STATUS_FILL_COLOURS.get(status, "#f5f5f5")
        svg_parts.append(
            '<a href="#%s"><circle cx="%d" cy="%d" r="9" fill="%s" stroke="#333333" stroke-width="1.5">'
            "<title>%s (%s)</title></circle></a>"
            % (
                html.escape(future_work.fw_id),
                svg_x,
                svg_y,
                fill_colour,
                html.escape(future_work.statement),
                html.escape(status),
            )
        )
        svg_parts.append(
            '<text x="%d" y="%d" font-size="11">%s</text>'
            % (svg_x + 12, svg_y + 4, html.escape(future_work.citekey))
        )
    table_rows = []
    for future_work in corpus.future_works:
        status = status_by_future_work.get(future_work.fw_id, "unjudgeable")
        table_rows.append(
            '<tr id="%s"><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>'
            % (
                html.escape(future_work.fw_id),
                html.escape(future_work.fw_id),
                html.escape(future_work.citekey),
                html.escape(status),
                html.escape(future_work.statement),
            )
        )
    paper_names = ", ".join(sorted(corpus.papers))
    return (
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<title>Research Map</title></head><body>"
        "<h1>Research Map</h1>"
        "<p>Papers in the corpus: %s</p>"
        "<p>Colour marks the coverage status; every colour is also written "
        "as text in the table below. Click a circle to jump to its source "
        "sentence.</p>"
        "<svg width=\"%d\" height=\"%d\" viewBox=\"0 0 %d %d\" xmlns=\"http://www.w3.org/2000/svg\">%s</svg>"
        "<table><thead><tr><th>Future work</th><th>Paper</th>"
        "<th>Status</th><th>Statement</th></tr></thead><tbody>%s</tbody></table>"
        "</body></html>"
        % (
            html.escape(paper_names),
            SVG_WIDTH,
            SVG_HEIGHT,
            SVG_WIDTH,
            SVG_HEIGHT,
            "".join(svg_parts),
            "".join(table_rows),
        )
    )


def _Normalize_Points_For_Svg(points):
    """Scale Layout Coordinates Into The SVG Window With A Margin."""
    if not points:
        return {}
    xs = [point[0] for point in points.values()]
    ys = [point[1] for point in points.values()]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max_x - min_x or 1.0
    span_y = max_y - min_y or 1.0
    return {
        node_id: (
            int(SVG_MARGIN + (point[0] - min_x) / span_x * (SVG_WIDTH - 2 * SVG_MARGIN)),
            int(SVG_MARGIN + (max_y - point[1]) / span_y * (SVG_HEIGHT - 2 * SVG_MARGIN)),
        )
        for node_id, point in points.items()
    }


def _To_Drawio_Coordinates(point):
    """Map A Layout Point To Drawio Pixel Coordinates."""
    return (
        int(DRAWIO_OFFSET_X + point[0] * DRAWIO_SCALE),
        int(DRAWIO_OFFSET_Y + point[1] * DRAWIO_SCALE),
    )


def _Build_Drawio_Text(corpus, coverage, layout, status_by_future_work, points):
    """Build The Drawio File Text: Axis Groups, Nodes And Connectors."""
    mxfile = ET.Element("mxfile", {"host": "contributions-map-viewer"})
    diagram = ET.SubElement(
        mxfile, "diagram", {"id": "research-map", "name": DRAWIO_DIAGRAM_NAME}
    )
    model = ET.SubElement(
        diagram,
        "mxGraphModel",
        {"dx": "0", "dy": "0", "grid": "1", "gridSize": "10", "guides": "1"},
    )
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", {"id": "0"})
    ET.SubElement(root, "mxCell", {"id": "1", "parent": "0"})
    cell_index = [2]

    def next_cell_id():
        cell_id = "cell_%d" % cell_index[0]
        cell_index[0] += 1
        return cell_id

    axis_group_by_node = {}
    for axis_index, axis in enumerate(layout.axes):
        for node_id in axis.node_ids:
            axis_group_by_node[node_id] = axis_index

    # AxisGroups — One Group Cell Per Axis, Bounding Its Member Vertices
    axis_groups = {}
    for axis_index, axis in enumerate(layout.axes):
        member_rects = []
        for node_id in axis.node_ids:
            vertex_x, vertex_y = _To_Drawio_Coordinates(points.get(node_id, (0.0, 0.0)))
            if node_id in corpus.papers:
                member_rects.append((vertex_x + 190, vertex_y, 140, 40))
            else:
                member_rects.append((vertex_x, vertex_y, 180, 60))
        if not member_rects:
            continue
        group_x = min(rect[0] for rect in member_rects) - 20
        group_y = min(rect[1] for rect in member_rects) - 20
        group_width = max(rect[0] + rect[2] for rect in member_rects) - group_x + 20
        group_height = max(rect[1] + rect[3] for rect in member_rects) - group_y + 20
        # ClampGroupOrigin — Children Are Relative To The Stored Origin
        group_x = max(group_x, 10)
        group_y = max(group_y, 10)
        group_id = next_cell_id()
        axis_groups[axis_index] = (group_id, group_x, group_y)
        _Add_Group(
            root,
            group_id,
            " ".join(axis.name_hint_terms) or "axis %d" % axis_index,
            group_x,
            group_y,
            group_width,
            group_height,
        )

    node_cell_ids = {}
    used_paper_positions = set()
    for future_work in corpus.future_works:
        status = status_by_future_work.get(future_work.fw_id, "unjudgeable")
        point = points.get(future_work.fw_id, (0.0, 0.0))
        vertex_x, vertex_y = _To_Drawio_Coordinates(point)
        parent_id, parent_x, parent_y = _Group_For_Node(
            future_work.fw_id, axis_group_by_node, axis_groups
        )
        label = "%s: %s" % (future_work.citekey, future_work.statement)
        node_cell_ids[future_work.fw_id] = _Add_Vertex(
            root,
            next_cell_id(),
            label,
            vertex_x - parent_x,
            vertex_y - parent_y,
            180,
            60,
            STATUS_FILL_COLOURS.get(status, "#f5f5f5"),
            parent_id,
        )
    for paper in corpus.papers.values():
        point = points.get(paper.citekey, (0.0, 0.0))
        vertex_x, vertex_y = _To_Drawio_Coordinates(point)
        # StaggerPapers — Papers Sharing One Point Are Stacked, Not Superimposed
        while (vertex_x, vertex_y) in used_paper_positions:
            vertex_y += 50
        used_paper_positions.add((vertex_x, vertex_y))
        parent_id, parent_x, parent_y = _Group_For_Node(
            paper.citekey, axis_group_by_node, axis_groups
        )
        node_cell_ids[paper.citekey] = _Add_Vertex(
            root,
            next_cell_id(),
            paper.citekey,
            vertex_x + 190 - parent_x,
            vertex_y - parent_y,
            140,
            40,
            PAPER_FILL_COLOUR,
            parent_id,
        )
    for coverage_row in coverage:
        if not coverage_row.contribution_citekey:
            continue
        source_id = node_cell_ids.get(coverage_row.fw_id)
        target_id = node_cell_ids.get(coverage_row.contribution_citekey)
        if source_id and target_id:
            _Add_Edge(root, next_cell_id(), source_id, target_id)
    tree = ET.ElementTree(mxfile)
    ET.indent(tree, space="  ")
    return ET.tostring(mxfile, encoding="utf-8", xml_declaration=True).decode("utf-8")


def _Group_For_Node(node_id, axis_group_by_node, axis_groups):
    """Return The Group Cell And Origin A Node Belongs To, Or The Root."""
    axis_index = axis_group_by_node.get(node_id)
    if axis_index is None or axis_index not in axis_groups:
        return "1", 0, 0
    group_id, group_x, group_y = axis_groups[axis_index]
    return group_id, group_x, group_y


def _Add_Group(root, cell_id, label, x, y, width, height):
    """Add One Axis Group Cell To A Drawio Root."""
    cell = ET.SubElement(
        root,
        "mxCell",
        {
            "id": cell_id,
            "value": label,
            "style": "group;fillColor=%s;strokeColor=#8e6bb5;dashed=1;" % AXIS_FILL_COLOUR,
            "vertex": "1",
            "connectable": "0",
            "parent": "1",
        },
    )
    ET.SubElement(
        cell,
        "mxGeometry",
        {
            "x": str(max(x, 10)),
            "y": str(max(y, 10)),
            "width": str(width),
            "height": str(height),
            "as": "geometry",
        },
    )
    return cell_id


def _Add_Vertex(root, cell_id, label, x, y, width, height, fill_colour, parent_id="1"):
    """Add One Shaped Node To A Drawio Root And Return Its Cell Identifier."""
    style = (
        "rounded=1;whiteSpace=wrap;html=1;fillColor=%s;strokeColor=#333333;"
        % fill_colour
    )
    cell = ET.SubElement(
        root,
        "mxCell",
        {"id": cell_id, "value": label, "style": style, "vertex": "1", "parent": parent_id},
    )
    ET.SubElement(
        cell,
        "mxGeometry",
        {
            "x": str(max(x, 10)),
            "y": str(max(y, 10)),
            "width": str(width),
            "height": str(height),
            "as": "geometry",
        },
    )
    return cell_id


def _Add_Edge(root, cell_id, source_id, target_id):
    """Add One Connector Between Two Drawio Cells."""
    cell = ET.SubElement(
        root,
        "mxCell",
        {
            "id": cell_id,
            "edge": "1",
            "source": source_id,
            "target": target_id,
            "parent": "1",
            "style": "edgeStyle=orthogonalEdgeStyle;rounded=0;",
        },
    )
    ET.SubElement(cell, "mxGeometry", {"relative": "1", "as": "geometry"})


def _Convert_Drawio_To_TikZ(drawio_path):
    """Convert A Drawio File To TikZ With The Sibling Drawio2TikZ Skill.

    The sibling script is trusted code from the same ResearchTools
    checkout; the loader verifies the resolved path stays inside the
    skills tree before executing it.
    """
    skills_root = Path(__file__).resolve().parents[2]
    drawio2tikz_path = (
        skills_root / "drawio2tikz" / "scripts" / "drawio2tikz.py"
    )
    if not drawio2tikz_path.exists():
        raise ValueError(
            "Missing sibling skill script: %s (expected at .claude/skills/drawio2tikz/scripts/drawio2tikz.py)"
            % "drawio2tikz/scripts/drawio2tikz.py"
        )
    resolved_path = drawio2tikz_path.resolve()
    if skills_root not in resolved_path.parents:
        raise ValueError(
            "Sibling skill script resolves outside the skills tree: %s"
            % resolved_path.name
        )
    module_spec = importlib.util.spec_from_file_location(
        "drawio2tikz", drawio2tikz_path
    )
    drawio2tikz_module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(drawio2tikz_module)
    diagrams = drawio2tikz_module.load_diagrams(str(drawio_path))
    matching_diagrams = [
        diagram
        for diagram in diagrams
        if DRAWIO_DIAGRAM_NAME.lower() in (diagram.get("name", "").lower())
    ]
    if len(matching_diagrams) != 1:
        raise ValueError(
            "%s: expected exactly one diagram named %s, found %d"
            % (drawio_path.name, DRAWIO_DIAGRAM_NAME, len(matching_diagrams))
        )
    cells = drawio2tikz_module.collect_cells(matching_diagrams[0])
    emitter = drawio2tikz_module.Emitter(cells, 0.0264, None, 10, "auto")
    body = "\n".join(emitter.run())
    return (
        "\\begin{figure}[H]\n\\centering\n"
        "\\resizebox{\\linewidth}{!}{%\n\\begin{tikzpicture}\n"
        + body
        + "\n\\end{tikzpicture}%\n}\n"
        "\\caption{Research map of the corpus.\\label{fig:research-map}}\n"
        "\\end{figure}\n"
    )
