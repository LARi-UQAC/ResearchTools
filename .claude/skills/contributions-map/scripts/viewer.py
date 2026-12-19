# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Interactive Viewer For The Research Map (HTML Rendering Path).

# BuildInteractiveHtml — Render The Map JSON As The Validated Viewer

The viewer itself is the data file ``viewer_template.html``: the page the
owner validated (settings panel, force sliders, wheel zoom, drag, detail
bubble, cloud rotation, TikZ export, local-model button). It is cut from
the example generator and never retyped, so this module holds only the
harness: placeholders are filled, the verbatim source sentences are kept
as a static table for reading without JavaScript, and a covering
sentence can re-route a coverage arrow.

Pipeline stage: called by ``render_map.Write_All_Outputs`` after the map
JSON is built. Standard library only, no network at render time.
"""

import html
import json
from pathlib import Path

# TemplatePath — The Viewer Page, Kept As Data Beside This Module
TEMPLATE_PATH = Path(__file__).resolve().parent / "viewer_template.html"

# Placeholders — Every Token The Template Expects To Be Replaced
PLACEHOLDER_MAP_JSON = "__MAP_JSON__"
PLACEHOLDER_TITLE_JSON = "__MAP_TITLE_JSON__"
PLACEHOLDER_BASENAME_JSON = "__MAP_BASENAME_JSON__"

# FinalStatuses — Statuses A Covering Entry May Re-Route
COVERING_STATUSES = ("covered", "partially-covered")

BODY_CLOSING_TAG = "</body>"


def _Script_Json(value):
    """Serialise A Value For A <script> Element Without Breaking Out.

    Inputs: value (any JSON-serialisable object).
    Outputs: str; ampersand, angle brackets and the two JavaScript line
    separators are escaped, so a verbatim sentence holding ``</script>``
    cannot end the data block or inject markup.
    """
    return (
        json.dumps(value, ensure_ascii=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _Build_Source_Table(map_data):
    """Build The Static Table Of Verbatim Future-Work Sentences.

    Inputs: map_data (dict with ``nodes``).
    Outputs: str; an HTML block, one row per future work with its status
    written as text. It is the reading path without JavaScript and the
    traceability contract of the skill (never colour alone).
    """
    rows = []
    for node in map_data["nodes"]:
        if node.get("type") != "future_work":
            continue
        rows.append(
            '<tr id="%s"><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>'
            % (
                html.escape(str(node["id"]), quote=True),
                html.escape(str(node["id"])),
                html.escape(str(node.get("citekey", ""))),
                html.escape(str(node.get("status", ""))),
                html.escape(str(node.get("label", ""))),
            )
        )
    return (
        '<section id="source-sentences"><h2>Source sentences</h2>'
        "<table><thead><tr><th>Future work</th><th>Paper</th>"
        "<th>Status</th><th>Statement</th></tr></thead><tbody>%s</tbody></table>"
        "</section>" % "".join(rows)
    )


def Build_Interactive_Html(map_data, title, basename):
    """Render The Map JSON As The Interactive Viewer Page.

    Purpose: produce the standalone ``<basename>_research_map.html``.
    Inputs: map_data (dict, ``nodes`` and ``edges`` of the map JSON),
    title (str, shown by the page), basename (str, already validated by
    the caller; it scopes the browser's saved layout so two maps opened
    in one browser never share dragged positions).
    Outputs: str, a complete HTML document.
    Raises: FileNotFoundError naming the template when it is missing, so
    the page is never silently replaced by something weaker (R8).
    """
    if not TEMPLATE_PATH.is_file():
        raise FileNotFoundError("Missing viewer template: %s" % TEMPLATE_PATH)
    page = TEMPLATE_PATH.read_text(encoding="utf-8")
    replacements = {
        PLACEHOLDER_MAP_JSON: _Script_Json(map_data),
        PLACEHOLDER_TITLE_JSON: _Script_Json(title),
        PLACEHOLDER_BASENAME_JSON: _Script_Json(basename),
    }
    for placeholder, replacement in replacements.items():
        if page.count(placeholder) != 1:
            raise ValueError(
                "Viewer template %s must hold %s exactly once" % (TEMPLATE_PATH, placeholder)
            )
        page = page.replace(placeholder, replacement)
    head, separator, tail = page.rpartition(BODY_CLOSING_TAG)
    if not separator:
        raise ValueError("Viewer template %s has no %s" % (TEMPLATE_PATH, BODY_CLOSING_TAG))
    return head + _Build_Source_Table(map_data) + separator + tail


def Apply_Covering(map_data, covering):
    """Re-Route Each Coverage Arrow To The Sentence That Establishes It.

    Purpose: the skill's edge runs future work to paper; it becomes
    contribution sentence to future work, so the arrow joins the covering
    sentence. The edge keeps its type (covers or partially-covers) and the
    paper stays reachable through the sentence's belongs-to edge.
    Inputs: map_data (dict, mutated and returned), covering (dict mapping
    a future-work id to the id of the contribution node that covers it).
    Outputs: dict, the same map_data.
    Raises: ValueError naming the future-work id when an entry is not a
    future work, has no final status, points at no contribution sentence
    or at the future work's own paper, lacks a verified year, is not later
    than the future work (covered) or earlier (partially-covered), has no
    single matching edge, or targets another paper than the covering one.
    """
    nodes = {node["id"]: node for node in map_data["nodes"]}
    papers_by_citekey = {
        node.get("citekey"): node
        for node in map_data["nodes"]
        if node.get("type") == "paper"
    }
    for fw_id, contribution_id in covering.items():
        future_work = nodes.get(fw_id)
        contribution = nodes.get(contribution_id)
        if future_work is None or future_work.get("type") != "future_work":
            raise ValueError("covering entry %s is not a future-work node" % fw_id)
        if future_work.get("status") not in COVERING_STATUSES:
            raise ValueError(
                "covering entry %s has non-final status %r" % (fw_id, future_work.get("status"))
            )
        if contribution is None or contribution.get("type") != "contribution":
            raise ValueError(
                "covering entry %s is not a contribution node: %s" % (fw_id, contribution_id)
            )
        if not str(contribution.get("label", "")).strip():
            raise ValueError("covering entry %s: contribution %s has no sentence" % (fw_id, contribution_id))
        if contribution.get("citekey") == future_work.get("citekey"):
            raise ValueError("covering entry %s points to its own paper" % fw_id)
        covering_paper = papers_by_citekey.get(contribution.get("citekey"))
        if covering_paper is None:
            raise ValueError(
                "covering entry %s: contribution %s has no paper node" % (fw_id, contribution_id)
            )
        future_work_year = future_work.get("year")
        covering_year = covering_paper.get("year")
        if not isinstance(future_work_year, int) or not isinstance(covering_year, int):
            raise ValueError("covering entry %s lacks a verified year" % fw_id)
        if future_work["status"] == "covered" and covering_year <= future_work_year:
            raise ValueError("covering entry %s is not later than the future work" % fw_id)
        if future_work["status"] == "partially-covered" and covering_year < future_work_year:
            raise ValueError("covering entry %s predates the future work" % fw_id)
    for fw_id, contribution_id in covering.items():
        future_work = nodes[fw_id]
        contribution = nodes[contribution_id]
        expected_type = "covers" if future_work["status"] == "covered" else "partially-covers"
        matching = [
            edge
            for edge in map_data["edges"]
            if edge.get("type") == expected_type and edge.get("source") == fw_id
        ]
        if len(matching) != 1:
            raise ValueError("covering entry %s needs exactly one %s edge" % (fw_id, expected_type))
        edge = matching[0]
        target_paper = nodes.get(edge.get("target"))
        if (
            target_paper is None
            or target_paper.get("type") != "paper"
            or target_paper.get("citekey") != contribution.get("citekey")
        ):
            raise ValueError("covering entry %s edge does not target the covering paper" % fw_id)
        edge["source"] = contribution_id
        edge["target"] = fw_id
    return map_data
