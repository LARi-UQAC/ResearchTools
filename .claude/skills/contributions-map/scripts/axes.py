# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Research Axes (PCA-Like Two-Dimensional Layout) And Overlap Zones.

# ComputeLayout — Lay Out The Corpus On Two Principal Axes

A paper-by-concept matrix (concepts are normalised keywords, future-work
categories and contribution kinds) is reduced to two components by a
truncated singular value decomposition — ``numpy`` when importable, a
deterministic power-iteration fallback otherwise. The calling agent names
the axes from ``name_hint_terms``; this script never names an axis.

Warning, documented for the protocol: two-dimensional distances on the
map are a reading aid, not a calibrated measure of scientific proximity.
"""

import math
from collections import Counter
from dataclasses import dataclass, field

from map_common import Collect_Node_Tokens, Normalize_Text

# AxisClusteringThreshold — Minimum Cosine Similarity To Share One Axis
AXIS_CLUSTERING_THRESHOLD = 0.5

# FallbackNodeLimit — Largest Corpus The Pure-Python Layout Handles
FALLBACK_NODE_LIMIT = 1000


@dataclass
class ResearchAxis:
    """One Research Axis: Hint Terms And The Nodes Belonging To It."""

    name_hint_terms: list
    node_ids: list


@dataclass
class Overlap:
    """One Overlap Zone: Concepts Shared By Two Research Axes."""

    axis_a: int
    axis_b: int
    shared_concepts: list


@dataclass
class Layout:
    """The Two-Dimensional Map: Points, Axes And Overlap Zones."""

    points: dict
    axes: list
    overlaps: list


def Compute_Layout(corpus, coverage):
    """Compute The Two-Dimensional Layout For A Corpus And Its Coverage.

    The layout is purely concept-based: ``coverage`` is accepted for
    interface stability (callers already pass it) and reserved for a
    future status-weighted layout; it does not affect the coordinates.
    """
    node_tokens = _Collect_Node_Tokens(corpus)
    node_ids = sorted(node_tokens)
    concepts = sorted({token for tokens in node_tokens.values() for token in tokens})
    points = _Compute_Points(node_ids, node_tokens, concepts)
    axes = _Cluster_Axes(node_ids, node_tokens)
    overlaps = _Find_Overlaps(axes, node_tokens)
    return Layout(points=points, axes=axes, overlaps=overlaps)


def _Collect_Node_Tokens(corpus):
    """Collect Concept Tokens For Every Future Work And Every Paper."""
    return Collect_Node_Tokens(corpus)


def _Compute_Points(node_ids, node_tokens, concepts):
    """Reduce The Paper-By-Concept Matrix To Two Deterministic Coordinates."""
    if not node_ids or not concepts:
        return {node_id: (0.0, 0.0) for node_id in node_ids}
    matrix = []
    for node_id in node_ids:
        token_counts = Counter(node_tokens[node_id])
        matrix.append(
            [float(token_counts.get(concept, 0)) for concept in concepts]
        )
    centered_matrix = _Center_Columns(matrix)
    coordinates = _Truncated_Svd_Two_Components(centered_matrix, node_ids)
    if coordinates and node_ids[0] in coordinates and coordinates[node_ids[0]][0] > 0:
        # OrientAxis — The First Node (Sorted Order) Sits On The Negative Side
        coordinates = {
            node_id: (-x, y) for node_id, (x, y) in coordinates.items()
        }
    return coordinates


def _Center_Columns(matrix):
    """Centre Each Matrix Column On Its Mean (PCA Centring)."""
    column_count = len(matrix[0])
    column_means = [
        sum(row[column] for row in matrix) / len(matrix) for column in range(column_count)
    ]
    return [
        [value - column_means[column] for column, value in enumerate(row)]
        for row in matrix
    ]


def _Truncated_Svd_Two_Components(matrix, node_ids):
    """Return Two-Component Row Coordinates, With A Pure-Python Fallback.

    The fallback builds an n-by-n Gram matrix: beyond
    FALLBACK_NODE_LIMIT nodes it refuses and asks for numpy instead of
    risking an out-of-memory crash.
    """
    try:
        import numpy

        centred = numpy.array(matrix, dtype=float)
        try:
            left_vectors, singular_values, _ = numpy.linalg.svd(
                centred, full_matrices=False
            )
        except numpy.linalg.LinAlgError:
            return _Power_Iteration_Two_Components(matrix, node_ids)
        coordinates = {}
        row_count = len(matrix)
        for row_index in range(row_count):
            first = (
                float(left_vectors[row_index][0] * singular_values[0])
                if singular_values.size > 0
                else 0.0
            )
            second = (
                float(left_vectors[row_index][1] * singular_values[1])
                if singular_values.size > 1
                else 0.0
            )
            coordinates[node_ids[row_index]] = (first, second)
        return coordinates
    except ImportError:
        if len(matrix) > FALLBACK_NODE_LIMIT:
            raise ValueError(
                "Corpus has %d nodes: the pure-Python layout fallback supports "
                "at most %d — install numpy for larger corpora"
                % (len(matrix), FALLBACK_NODE_LIMIT)
            ) from None
        return _Power_Iteration_Two_Components(matrix, node_ids)


def _Power_Iteration_Two_Components(matrix, node_ids):
    """Deterministic Two-Component Reduction Without Numpy (Fixed Seed)."""
    row_count = len(matrix)
    column_count = len(matrix[0])
    gram_matrix = [
        [
            sum(matrix[row_index][column_index] * matrix[other_index][column_index] for column_index in range(column_count))
            for other_index in range(row_count)
        ]
        for row_index in range(row_count)
    ]
    first_vector, first_value = _Power_Iterate(gram_matrix)
    deflated_matrix = [
        [
            gram_matrix[row_index][other_index] - first_value * first_vector[row_index] * first_vector[other_index]
            for other_index in range(row_count)
        ]
        for row_index in range(row_count)
    ]
    second_vector, second_value = _Power_Iterate(deflated_matrix)
    first_scale = math.sqrt(max(first_value, 0.0))
    second_scale = math.sqrt(max(second_value, 0.0))
    return {
        node_ids[row_index]: (
            first_vector[row_index] * first_scale,
            second_vector[row_index] * second_scale,
        )
        for row_index in range(row_count)
    }


def _Power_Iterate(matrix, iterations=100):
    """Power Iteration From Fixed Start Vectors; Returns Vector And Value.

    The start vector must not be the all-ones vector: on a centred
    matrix the all-ones vector lies in the null space of the Gram matrix
    (every centred column sums to zero), so the iteration would collapse
    to zero. Two deterministic starts are tried in order.
    """
    size = len(matrix)
    start_vectors = [
        [float(index + 1) for index in range(size)],
        [1.0 if index % 2 == 0 else -1.0 for index in range(size)],
    ]
    for start_vector in start_vectors:
        vector = list(start_vector)
        collapsed = False
        for _ in range(iterations):
            next_vector = [
                sum(matrix[row_index][column_index] * vector[column_index] for column_index in range(size))
                for row_index in range(size)
            ]
            vector_norm = math.sqrt(sum(value * value for value in next_vector))
            if vector_norm == 0.0:
                collapsed = True
                break
            vector = [value / vector_norm for value in next_vector]
        if collapsed:
            continue
        eigenvalue = sum(
            vector[row_index] * sum(matrix[row_index][column_index] * vector[column_index] for column_index in range(size))
            for row_index in range(size)
        )
        if eigenvalue > 0.0:
            return vector, eigenvalue
    return [0.0] * size, 0.0


def _Cluster_Axes(node_ids, node_tokens):
    """Group Nodes Into Axes By Cosine Similarity Of Their Concept Vectors."""
    axes = []
    axis_token_sets = []
    for node_id in node_ids:
        node_set = set(node_tokens[node_id])
        placed = False
        for axis_index, axis_tokens in enumerate(axis_token_sets):
            if _Cosine_Similarity(node_set, axis_tokens) >= AXIS_CLUSTERING_THRESHOLD:
                axes[axis_index].node_ids.append(node_id)
                axis_token_sets[axis_index] |= node_set
                placed = True
                break
        if not placed:
            axes.append(ResearchAxis(name_hint_terms=[], node_ids=[node_id]))
            axis_token_sets.append(set(node_set))
    for axis, axis_tokens in zip(axes, axis_token_sets):
        axis.name_hint_terms = _Top_Terms(axis.node_ids, node_tokens)
    return axes


def _Top_Terms(node_ids, node_tokens, limit=3):
    """Return The Most Frequent Terms Of An Axis, Ties Broken Alphabetically."""
    term_counts = {}
    for node_id in node_ids:
        for token in node_tokens[node_id]:
            term_counts[token] = term_counts.get(token, 0) + 1
    ranked_terms = sorted(term_counts.items(), key=lambda item: (-item[1], item[0]))
    return [term for term, _ in ranked_terms[:limit]]


def _Cosine_Similarity(first_set, second_set):
    """Cosine Similarity Between Two Token Sets."""
    if not first_set or not second_set:
        return 0.0
    shared_count = len(first_set & second_set)
    return shared_count / math.sqrt(len(first_set) * len(second_set))


def _Find_Overlaps(axes, node_tokens):
    """Find Concepts Shared By At Least Two Research Axes."""
    axis_concepts = []
    for axis in axes:
        axis_concepts.append(
            {token for node_id in axis.node_ids for token in node_tokens[node_id]}
        )
    overlaps = []
    for first_index in range(len(axes)):
        for second_index in range(first_index + 1, len(axes)):
            shared_concepts = sorted(axis_concepts[first_index] & axis_concepts[second_index])
            if shared_concepts:
                overlaps.append(
                    Overlap(
                        axis_a=first_index,
                        axis_b=second_index,
                        shared_concepts=shared_concepts,
                    )
                )
    return overlaps
