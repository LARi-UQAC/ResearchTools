"""
Shared fixtures of the licence header suites (Issue #137): throwaway git repositories with fixed
dates and fictitious identities (R34), built in a temporary folder (R21).

Not a test module (no test_ prefix), imported by test_license_header_git.py, test_license_header.py,
test_license_header_manifest.py, test_license_header_guard.py and test_license_header_precommit.py.
Every repository sets user.name, user.email, commit.gpgsign=false and core.hooksPath to an empty
folder, so no global hook of the machine runs in a fixture.
"""

import os
import subprocess
from pathlib import Path
from typing import Optional

REPO = Path(__file__).resolve().parents[3]
SCRIPTS_DOCS = REPO / "scripts" / "docs"
AUTHOR = ("Jane Wick", "student@example.org")
SECOND_AUTHOR = ("Sam Doe", "sam@example.org")
FIRST_DATE = "1999-01-15T12:00:00+0000"
SECOND_DATE = "1999-06-20T12:00:00+0000"
GIT_TIMEOUT_S = 60


def run_git(root: Path, *args: str, env: Optional[dict] = None, check: bool = True) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Run git in a folder of a fixture and return its standard output.

    Inputs:
        root (Path): working folder. args (str): git arguments. env (dict): extra variables.
        check (bool): raise on a non-zero exit.

    Outputs:
        str: standard output, decoded as UTF-8.

    Raises:
        RuntimeError: check is true and git exited non-zero (the message holds its standard error).
    --------------------------------------------------------------------------
    """
    full_env = dict(os.environ)
    full_env.update(env or {})
    proc = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=str(root), env=full_env,
                          capture_output=True, timeout=GIT_TIMEOUT_S)
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.decode('utf-8', 'replace')}")
    return proc.stdout.decode("utf-8", "replace")


def make_repo(root: Path) -> Path:
    """
    --------------------------------------------------------------------------
    Purpose:
        Create an empty repository with a fixed identity and no hook.

    Inputs:
        root (Path): the folder to create.

    Outputs:
        Path: the same folder, now a git repository.
    --------------------------------------------------------------------------
    """
    root.mkdir(parents=True, exist_ok=True)
    hooks = root.parent / (root.name + "-nohooks")
    hooks.mkdir(exist_ok=True)
    run_git(root, "init", "-q")
    run_git(root, "config", "user.name", AUTHOR[0])
    run_git(root, "config", "user.email", AUTHOR[1])
    run_git(root, "config", "commit.gpgsign", "false")
    run_git(root, "config", "core.autocrlf", "false")
    run_git(root, "config", "core.hooksPath", str(hooks))
    return root


def write_file(root: Path, rel: str, content) -> Path:
    """
    --------------------------------------------------------------------------
    Purpose:
        Write a file of a fixture without touching git.

    Inputs:
        root (Path): repository folder. rel (str): relative path. content (str or bytes).

    Outputs:
        Path: the written file.
    --------------------------------------------------------------------------
    """
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return path


def commit_all(root: Path, message: str, author=AUTHOR, date: str = FIRST_DATE) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Stage everything and commit it with a fixed author and date.

    Inputs:
        root (Path): repository folder. message (str). author (tuple): name and e-mail.
        date (str): ISO date used for the author and the committer.

    Outputs:
        None.
    --------------------------------------------------------------------------
    """
    env = {"GIT_AUTHOR_NAME": author[0], "GIT_AUTHOR_EMAIL": author[1], "GIT_AUTHOR_DATE": date,
           "GIT_COMMITTER_NAME": author[0], "GIT_COMMITTER_EMAIL": author[1], "GIT_COMMITTER_DATE": date}
    run_git(root, "add", "-A")
    run_git(root, "commit", "-q", "--allow-empty", "-m", message, env=env)
