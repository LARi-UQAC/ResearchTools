# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Aider with one more rule: a model may only change ordinary files of the project. Run with the Python of Aider, same options as `aider`.
Why: with --yes, Aider accepts any path given by the model. A path like ..\\x leaves the project, and .git\\hooks or .aider.conf.yml would start a command with the rights of the user."""
import os, sys
from pathlib import Path

ALLOWED = {'.py', '.md', '.json', '.txt', '.toml', '.csv', '.rs', '.go', '.ts', '.html'}


def refusal(path, root, given=()):
    """Purpose: decide on one path given by the model. Inputs: path, project folder, files given with the task that nobody changes. Output: the reason of the refusal, or None. Links are followed before the decision."""
    try: inside = (Path(root) / path).resolve().relative_to(Path(root).resolve())
    except (ValueError, OSError): return 'outside the project'
    if any(p.startswith('.') or ':' in p or p != p.rstrip('. ') for p in (*inside.parts, *Path(path).parts)): return 'hidden or special name'
    if '/'.join(inside.parts).lower() in given: return 'given file'
    return None if inside.suffix.lower() in ALLOWED else 'type of file not allowed'


def main():
    """Output: exit code of Aider. Raises AttributeError when Aider no longer has the function that is guarded: nothing runs without the rule."""
    from aider.coders.base_coder import Coder
    from aider.main import main as aider
    before = Coder.allowed_to_edit; given = [x.lower() for x in os.environ.get('PROJECT_GIVEN', '').split(';') if x]

    def allowed_to_edit(self, path):
        why = refusal(path, self.root, given)
        if why: self.io.tool_error(f'REFUSED {path}: {why}'); return None
        return before(self, path)
    Coder.allowed_to_edit = allowed_to_edit
    return aider(sys.argv[1:])


if __name__ == '__main__': sys.exit(main())
