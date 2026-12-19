# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
license_header_manifest - the provenance manifest of the licence header tool (Issue #137).

For each file of a repository it reports the licence, the holder, the creation date, the date of
the last revision and the contributors taken from git history. A contributor whose e-mail address
matches the `author:` block of a profile file gets that profile's ORCID and ResearchGate link when
they are not empty. No e-mail address is ever written to the manifest. The manifest is
deterministic: files and contributors are sorted and no clock is read. Standard library only.

Pipeline stage: written by `license_header.py --manifest --out <file>`, and declared into the kit
by build_kit.py so a copy of ResearchTools carries the provenance of every file.
"""

from __future__ import annotations

from pathlib import Path

import license_header_git as git_layer
from license_header_core import Config

SCHEMA = 1


def _profile_index(repo_root: Path) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Map each profile author's e-mail address (lower case) to its identifiers.

    Inputs:
        repo_root (Path): repository folder that holds profiles/.

    Outputs:
        dict[str, dict[str, str]]: e-mail to {orcid, researchgate}, profiles without an e-mail
        left out. The template file is skipped.
    --------------------------------------------------------------------------
    """
    index = {}
    folder = Path(repo_root) / "profiles"
    if not folder.is_dir():
        return index
    for path in sorted(folder.glob("*.yaml")):
        if path.stem == "_template":
            continue
        fields = git_layer.profile_author_fields(path)
        email = fields["email"].strip().lower()
        if email:
            index[email] = {"orcid": fields["orcid"], "researchgate": fields["researchgate"]}
    return index


def build_manifest(repo_root: Path, rels: list, config: Config, licence_id: str, timeout_s: int) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the provenance manifest of a list of files.

    Inputs:
        repo_root (Path): repository folder. rels (list[str]): repository-relative paths.
        config (Config): settings (holder). licence_id (str): identifier read from LICENSE.
        timeout_s (int): git timeout for the per-file fallback (the history pass uses history_timeout_s).

    Outputs:
        dict: schema, licence_id, holder, files (sorted by path, each with path, licence, holder,
        created, last_revised and contributors sorted by name) and untracked (sorted paths of the
        files git has no history for). A contributor is {name} plus orcid and researchgate when a
        profile matches and they are not empty.

    Raises:
        GitError: git failed.
    --------------------------------------------------------------------------
    """
    profiles = _profile_index(repo_root)
    index = git_layer.history_index(repo_root, config.history_timeout_s)
    files = []
    untracked = []
    for rel in sorted(set(rels)):
        known = index.get(rel)
        created = known.created if known else git_layer.creation_date(repo_root, rel, timeout_s)
        if created is None:
            untracked.append(rel)
            files.append({"path": rel, "licence": licence_id, "holder": config.holder,
                          "created": "", "last_revised": "", "contributors": []})
            continue
        people = []
        people_of_file = known.contributors if known else git_layer.contributors(repo_root, rel, timeout_s)
        for name, email in people_of_file:
            person = {"name": name}
            match = profiles.get(email.strip().lower())
            if match:
                for key in ("orcid", "researchgate"):
                    if match[key]:
                        person[key] = match[key]
            people.append(person)
        people.sort(key=lambda p: p["name"])
        files.append({"path": rel, "licence": licence_id, "holder": config.holder, "created": created,
                      "last_revised": (known.last_revised if known else git_layer.last_revision_date(repo_root, rel, timeout_s)) or "",
                      "contributors": people})
    return {"schema": SCHEMA, "licence_id": licence_id, "holder": config.holder,
            "files": files, "untracked": untracked}
