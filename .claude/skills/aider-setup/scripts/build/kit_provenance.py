# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
kit_provenance.py - write provenance.json into the assembled aider kit (Issue #137).

For every file the kit ships it records the licence and the holder, and, for a file copied from a
source in the repository, its creation date, last revision and contributors taken from git history,
joined to a profile for the ORCID and ResearchGate link (scripts/docs/license_header_manifest.py).
A file the build generated has no source and gets licence and holder only. No e-mail address is
written. The file is declared through kit_manifest.declare because publish_kit.ps1 refuses an
undeclared file.

Pipeline stage: called once by build_kit.py after the declaration is written, so the three steps that
follow (finish_kit.py and the others) see provenance.json already declared. It lives in its own
module because build_kit.py runs the whole build when it is loaded, which no test may do.
"""

import json
import pathlib
import sys

import kit_manifest

PROVENANCE_NAME = "provenance.json"
SCHEMA = 1


def _tool(repo_root: pathlib.Path):
    """
    --------------------------------------------------------------------------
    Purpose:
        Import the licence header modules of the repository being built from.

    Inputs:
        repo_root (pathlib.Path): the ResearchTools clone.

    Outputs:
        tuple: the modules license_header_core, license_header_git, license_header_manifest.
    --------------------------------------------------------------------------
    """
    docs = str(pathlib.Path(repo_root) / "scripts" / "docs")
    if docs not in sys.path:
        sys.path.insert(0, docs)
    import license_header_core
    import license_header_git
    import license_header_manifest
    return license_header_core, license_header_git, license_header_manifest


def write_provenance(out: pathlib.Path, sources, declared, repo_root: pathlib.Path) -> pathlib.Path:
    """
    --------------------------------------------------------------------------
    Purpose:
        Write provenance.json at the kit root and declare it.

    Inputs:
        out (pathlib.Path): the assembled kit directory.
        sources (iterable of (str, str)): pairs (repository-relative source path, kit-relative path).
        declared (iterable of str): every kit-relative path the build declared, either separator.
        repo_root (pathlib.Path): the ResearchTools clone that holds the sources and the data file.

    Outputs:
        pathlib.Path: provenance.json. Its files are sorted by kit path (forward slashes), each
        {path, licence, holder} plus created, last_revised and contributors when a source exists.

    Raises:
        ValueError: a source path is not a file of the repository.
        ConfigError, GitError: the data file or git is unusable (see the licence header modules).
    --------------------------------------------------------------------------
    """
    core, git_layer, manifest = _tool(repo_root)
    repo_root = pathlib.Path(repo_root)
    config = core.load_config(repo_root / "scripts" / "docs" / "license-header.json")
    licence_id = git_layer.read_licence_id(repo_root / "LICENSE")
    pairs = [(str(src).replace("\\", "/"), str(dst).replace("\\", "/")) for src, dst in sources]
    for src, _ in pairs:
        if not (repo_root / src).is_file():
            raise ValueError(f"provenance source is not a file of the repository: {src}")
    built = manifest.build_manifest(repo_root, [src for src, _ in pairs], config, licence_id, config.git_timeout_s)
    by_source = {entry["path"]: entry for entry in built["files"]}
    files = {}
    for src, dst in pairs:
        entry = dict(by_source[src])
        entry["path"] = dst
        files[dst] = entry
    for rel in declared:
        kit_rel = str(rel).replace("\\", "/")
        if kit_rel not in files:
            files[kit_rel] = {"path": kit_rel, "licence": licence_id, "holder": config.holder}
    document = {"schema": SCHEMA, "licence_id": licence_id, "holder": config.holder,
                "files": [files[key] for key in sorted(files)]}
    target = pathlib.Path(out) / PROVENANCE_NAME
    target.write_text(json.dumps(document, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    kit_manifest.declare(pathlib.Path(out), [PROVENANCE_NAME])
    return target
