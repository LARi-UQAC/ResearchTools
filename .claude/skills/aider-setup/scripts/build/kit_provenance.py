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

Pipeline stage: written a first time by build_kit.py, then REFRESHED as the last step of the build
(`python kit_provenance.py <kit>`, after finish_kit.py, newproject_ps1.py and patch_setup.py), because
those steps declare files of their own (setup.ps1, README.md, new-project.ps1, the git hooks) that
the first write could not list. `--verify` exits 2 when a declared file has no entry. It lives in its
own module because build_kit.py runs the whole build when it is loaded, which no test may do.
"""

import argparse
import json
import pathlib
import sys

import kit_manifest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import plan_clean  # noqa: E402

PROVENANCE_NAME = "provenance.json"
SCHEMA = 1
# Documents of the kit that a model reads at each call. provenance.json keeps their licence.
MODEL_DOCUMENTS = ("config/conventions.md", "config/rules.md", "config/skills/",
                   "examples/robot-planner-plans/")


def without_header(rel: str, text: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Remove the licence comment of a document the local models read, and of no other file.

    Inputs:
        rel (str): the kit-relative path, forward slashes.
        text (str): the content of the source.

    Outputs:
        str: the content to ship; a front matter stays, code is never changed.
    --------------------------------------------------------------------------
    """
    if not (rel.endswith(".md") and rel.startswith(MODEL_DOCUMENTS)):
        return text
    body = plan_clean.strip_front_matter(text)
    if body == text:
        return plan_clean.strip_licence_header(text)
    clean = plan_clean.strip_licence_header(body)
    return text if clean == body else text.replace("\r\n", "\n").replace(body, clean)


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
    for rel in list(declared) + [PROVENANCE_NAME]:
        kit_rel = str(rel).replace("\\", "/")
        if kit_rel not in files:
            files[kit_rel] = {"path": kit_rel, "licence": licence_id, "holder": config.holder}
    document = {"schema": SCHEMA, "licence_id": licence_id, "holder": config.holder,
                "files": [files[key] for key in sorted(files)]}
    target = pathlib.Path(out) / PROVENANCE_NAME
    target.write_text(json.dumps(document, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    kit_manifest.declare(pathlib.Path(out), [PROVENANCE_NAME])
    return target


def sources_path(out: pathlib.Path) -> pathlib.Path:
    """
    --------------------------------------------------------------------------
    Purpose:
        Where the (source, kit path) pairs of a build are kept for the later refresh.

    Inputs:
        out (pathlib.Path): the assembled kit directory.

    Outputs:
        pathlib.Path: a file BESIDE the kit, like its declaration, never inside it.
    --------------------------------------------------------------------------
    """
    out = pathlib.Path(out)
    return out.parent / (out.name + ".sources.json")


def save_sources(out: pathlib.Path, sources) -> pathlib.Path:
    """
    --------------------------------------------------------------------------
    Purpose:
        Keep the pairs of the copied files so a later step can rebuild the provenance.

    Inputs:
        out (pathlib.Path): the assembled kit directory. sources (iterable of (str, str)).

    Outputs:
        pathlib.Path: the file written.
    --------------------------------------------------------------------------
    """
    target = sources_path(out)
    target.write_text(json.dumps([[str(a), str(b)] for a, b in sources], indent=1) + "\n", encoding="utf-8")
    return target


def refresh(out: pathlib.Path, repo_root: pathlib.Path) -> pathlib.Path:
    """
    --------------------------------------------------------------------------
    Purpose:
        Rewrite provenance.json so it covers every file declared so far, including those the later
        build steps declared.

    Inputs:
        out (pathlib.Path): the assembled kit directory. repo_root (pathlib.Path): the clone.

    Outputs:
        pathlib.Path: provenance.json. A file with no saved source gets licence and holder only.

    Raises:
        As write_provenance.
    --------------------------------------------------------------------------
    """
    saved = sources_path(out)
    pairs = json.loads(saved.read_text(encoding="utf-8")) if saved.is_file() else []
    return write_provenance(out, [tuple(p) for p in pairs], kit_manifest._read(pathlib.Path(out)), repo_root)


def verify(out: pathlib.Path) -> list:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find the declared files that provenance.json does not list.

    Inputs:
        out (pathlib.Path): the assembled kit directory.

    Outputs:
        list[str]: sorted kit paths (forward slashes), empty when the file is complete. A missing
        provenance.json lists every declared file.
    --------------------------------------------------------------------------
    """
    target = pathlib.Path(out) / PROVENANCE_NAME
    listed = set()
    if target.is_file():
        listed = {entry["path"] for entry in json.loads(target.read_text(encoding="utf-8"))["files"]}
    declared = {rel.replace("\\", "/") for rel in kit_manifest._read(pathlib.Path(out))}
    return sorted(declared - listed)


def main(argv=None) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Command line: refresh the provenance of an assembled kit, or verify it.

    Inputs:
        argv (list[str] | None): the kit directory, then optionally --verify or --repo-root <dir>.

    Outputs:
        int: 0 done or complete, 2 --verify found a declared file with no entry (listed on
        standard output).
    --------------------------------------------------------------------------
    """
    parser = argparse.ArgumentParser(prog="kit_provenance", description="Refresh or verify provenance.json of a kit.")
    parser.add_argument("kit", help="the assembled kit directory")
    parser.add_argument("--verify", action="store_true", help="exit 2 when a declared file has no entry")
    parser.add_argument("--repo-root", default=str(pathlib.Path(__file__).resolve().parents[5]), help="the ResearchTools clone")
    args = parser.parse_args(argv)
    if args.verify:
        missing = verify(pathlib.Path(args.kit))
        for rel in missing:
            print(f"no provenance entry: {rel}")
        return 2 if missing else 0
    path = refresh(pathlib.Path(args.kit), pathlib.Path(args.repo_root))
    print(f"provenance written -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
