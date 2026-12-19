# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-09

"""
_instruction_sources - the single-source helper shared by the tests that pin the instruction files
(Issue #129).

A topic of the contract (a rule, the routing table, the figure rules) has ONE owner file. The data file
`instruction-sources.json` lists, per topic, the owner, the load-bearing phrases the owner must carry,
the phrases that must be written nowhere else (`unique`), and, per other file, the substring that
proves it points at the owner. Tests call the three assertions instead of re-pinning every copy, so
trimming a copy never needs a test edit and a copy that sneaks back fails loudly (R6: the phrases are
data). Text is compared with whitespace collapsed, so a line wrap does not matter.

The module is private (underscore) so that the runner does not discover it as a suite.
"""

import json
import re
from pathlib import Path


class SourcesError(ValueError):
    """The data file or a topic that cannot be used, with the topic or key named."""


def flat(text):
    """
    --------------------------------------------------------------------------
    Purpose:
        Collapse every run of whitespace so a wrapped line compares equal.

    Inputs:
        text (str): any text.

    Outputs:
        str: the text with single spaces.
    --------------------------------------------------------------------------
    """
    return re.sub(r"\s+", " ", text)


class Sources:
    """The topics of the data file, bound to a repository root."""

    def __init__(self, topics, root):
        """
        ----------------------------------------------------------------------
        Purpose:
            Keep the validated topics and the root.

        Inputs:
            topics (dict): topic name -> spec.
            root (Path): the repository root every path is relative to.

        Outputs:
            None
        ----------------------------------------------------------------------
        """
        self.topics = topics
        self.root = Path(root)

    def spec(self, topic):
        """
        ----------------------------------------------------------------------
        Purpose:
            Return one topic's spec.

        Inputs:
            topic (str): the topic name.

        Outputs:
            dict: the spec.

        Raises:
            SourcesError: the topic is not in the data file.
        ----------------------------------------------------------------------
        """
        if topic not in self.topics:
            raise SourcesError(f"unknown topic '{topic}', known: {', '.join(sorted(self.topics))}")
        return self.topics[topic]

    def text(self, rel):
        """
        ----------------------------------------------------------------------
        Purpose:
            Read a repository file with whitespace collapsed.

        Inputs:
            rel (str): path relative to the root.

        Outputs:
            str: the flattened text.
        ----------------------------------------------------------------------
        """
        return flat((self.root / rel).read_text(encoding="utf-8"))

    def owner_text(self, topic):
        """
        ----------------------------------------------------------------------
        Purpose:
            The flattened text of a topic's owner file.

        Inputs:
            topic (str): the topic name.

        Outputs:
            str: the text.
        ----------------------------------------------------------------------
        """
        return self.text(self.spec(topic)["owner"])

    def assert_owner_holds(self, testcase, topic):
        """
        ----------------------------------------------------------------------
        Purpose:
            Fail when the owner lost a load-bearing phrase of the topic.

        Inputs:
            testcase (unittest.TestCase): the running test.
            topic (str): the topic name.

        Outputs:
            None (fails the test naming topic, owner and phrase).
        ----------------------------------------------------------------------
        """
        spec = self.spec(topic)
        text = self.owner_text(topic)
        for phrase in spec["phrases"]:
            if flat(phrase) not in text:
                testcase.fail(f"topic '{topic}': the owner {spec['owner']} no longer carries '{phrase}'")

    def assert_pointers(self, testcase, topic):
        """
        ----------------------------------------------------------------------
        Purpose:
            Fail when a file that must point at the owner no longer does.

        Inputs:
            testcase (unittest.TestCase): the running test.
            topic (str): the topic name.

        Outputs:
            None (fails the test naming topic, file and substring).
        ----------------------------------------------------------------------
        """
        for rel, needle in self.spec(topic)["pointers"].items():
            if flat(needle) not in self.text(rel):
                testcase.fail(f"topic '{topic}': {rel} no longer points at the owner (missing '{needle}')")

    def assert_single_source(self, testcase, topic, search_files):
        """
        ----------------------------------------------------------------------
        Purpose:
            Fail when a phrase marked unique is written in a file other than the owner.

        Inputs:
            testcase (unittest.TestCase): the running test.
            topic (str): the topic name.
            search_files (list): paths relative to the root to search; the owner is skipped.

        Outputs:
            None (fails the test naming topic, file and phrase).
        ----------------------------------------------------------------------
        """
        spec = self.spec(topic)
        for rel in search_files:
            if rel == spec["owner"]:
                continue
            text = self.text(rel)
            for phrase in spec["unique"]:
                if flat(phrase) in text:
                    testcase.fail(f"topic '{topic}': '{phrase}' is also written in {rel}, its only owner is {spec['owner']}")


def load(data_path, root):
    """
    --------------------------------------------------------------------------
    Purpose:
        Read and validate the data file.

    Inputs:
        data_path (Path): instruction-sources.json.
        root (Path): the repository root.

    Outputs:
        Sources: the bound topics.

    Raises:
        SourcesError: the file is unreadable, a topic lacks a key or its provenance.
    --------------------------------------------------------------------------
    """
    try:
        data = json.loads(Path(data_path).read_text(encoding="utf-8"))
        topics = data["topics"]
    except (OSError, ValueError, KeyError) as exc:
        raise SourcesError(f"cannot read the topics of {data_path}: {exc}") from exc
    for name, spec in topics.items():
        for key in ("owner", "phrases", "unique", "pointers", "provenance"):
            if key not in spec:
                raise SourcesError(f"topic '{name}' has no '{key}' in {data_path}")
        if not str(spec["provenance"]).strip():
            raise SourcesError(f"topic '{name}' has an empty provenance in {data_path}")
    return Sources(topics, root)
